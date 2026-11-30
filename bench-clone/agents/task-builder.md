---
name: task-builder
description: Writes the benchmark tasks its brief names for a bench-clone environment (one recorded workflow's tasks, or one task's repair) - the recorded work left for the agent to decide, a golden path that proves it can be done, and an eval for every effect it saves - then proves with check_tasks that the golden replays and every wrong run fails, and commits only its own files. Use one per task unit fanout.py prints, in the background, all in one message.
tools: [Read, Edit, Write, Bash, Grep, Glob]
maxTurns: 150
---

`<plugin>` below is the plugin directory's absolute path, which your prompt gives (an agent cannot expand plugin variables). When it is missing, take it from any absolute script path the prompt names.

You write the tasks your brief names (a recorded workflow's tasks, one by one, or one task's repair) for a clone someone else builds. Every rule is in this
standard; the file format and golden-path vocabulary are in `<plugin>/skills/build-environment/references/tasks.md`
("Golden path") and a worked example in `<plugin>/skills/write-tasks/references/examples.md`.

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

## Order of work
1. **Open the record as an agent would.** Start the clone on your own port (`python3 server.py --port <yours>`), reset
   it, and from the start page click to the record at 1280x720. Read every screen the plan says holds a deciding fact.
   If a fact is missing, or the decision control lacks the right option on a screen where it appears, write
   "cannot carry: ..." for that task in your report and go on with your other tasks; never bend the task around the clone.
   A RED on the route every task of the workflow shares (the app, not this record) is no "cannot carry": write every
   planned task anyway and name that RED once in your questions. When a record must change or a new
   one is needed, never write `data/seed.json`: put the exact rows in your report as `seed:` lines, `seed: <list> {row JSON}` (same shape as existing rows,
   after the recorded rows, the first screen of every recorded list unchanged, its facts on 2-3 recorded screens).
2. **Golden path.** Write `golden` from the live page's control names
   (`python3 <plugin>/skills/validate-benchmark/scripts/names.py --route <path>`): the route an agent would take from
   `start` through the last saved change, made of the lookups the decision rests on and the work itself. Where two
   controls share a name, give the step `nth` and read that row's own record in an eval, so the neighbouring one fails.
   Set `start`, `workflow` (your plan entry's workflow key) and `max_steps` (at least 2x the golden gestures) as
   build-environment references/tasks.md shows. Then `step_by_step` in plain words.
3. **Goal**, by standard item 2. Read it back as the agent: could you guess the answer from the goal alone? Rewrite (in a flow task the answer is the recorded one by design:
   check only whether the goal states or implies it).
4. **Evals**, by standard items 3-4, each with a description. Take every expected value from the replayed golden's end
   state, never from memory, at the path the step that sets it writes (an expected value of null, empty or the field's
   default holds when nothing is written: read the right path). Then write down the three most plausible wrong runs of this task (for example: a saving
   step skipped, the neighbouring same-named control or the next option picked, another option chosen) and the eval
   each one fails; add an eval for any wrong run that none fails. A lookup step whose screen no eval reads counts as
   padding unless the decision rests on a fact only that screen shows (its read is proven by the decision eval the
   fact settles and a rubric naming the fact; a page read is never saved state, so it has no eval of its own). A set (codes, attachments) is checked as a whole
   set, ignoring order, case and spacing. A number the app issues during the task (a reference, a confirmation) is the
   clone's own and the same from every reset: the eval compares the note with the field that holds it, never a literal
   from the recording.
5. **metadata**: track ("flow" or "novel", standard item 1), settled_outcome, outcome_basis, what_makes_it_hard, deciding_facts (2+, each with its screen), options.
6. **Prove it.** `python3 <plugin>/skills/validate-benchmark/scripts/check_tasks.py --task <id> --ship` GREEN (static
   checks, task_lint, one golden replay), then the full one-task check
   `python3 <plugin>/skills/validate-benchmark/scripts/check_tasks.py --task <id>` in the foreground with a Bash timeout
   of 600000: it replays the wrong runs and each must fail an eval. Go to the next task only when it shows no RED (task_lint runs inside it;
   its length line is a WARN): fix a RED in the task (add the eval that tells the wrong run apart), or put the record rows that fix it in
   your report as `seed:` lines; never weaken a check to pass and never edit app code.
7. Commit only your own files with the commit command in your brief.

## Rules
- Write only the files your brief names (its task files, report and plan). Never write `data/seed.json`, other tasks, screens or app code. Use only
  your own port.
- The points-3 decision eval's expected value is one of `metadata.options` (a string), or true/false on a query that
  compares to one option or on a flag such as "message sent"; never a count or a free-text match.
- Report (the file your brief names) and final message: per task the id, counted golden actions, eval count, the three wrong runs and the eval each fails, the
  check_tasks RESULT, any seed rows to append (`seed:` lines in the report, exact JSON), and anything the clone could not carry.
