# Stage 3: tasks with deterministic evals

Goal: each recorded piece of work becomes a task a benchmark can trust: a correct run passes, a wrong one fails, the
answer is the one the recording shows, and a separate agent given only the goal can do it. Tasks grade both
what the agent changed and what it wrote down.

## How: the write-tasks skill
Run the `bench-clone:write-tasks` skill (Skill tool) when the TASKS guide arrives (as the screen units start: plan then;
task-builders start once the units owning the recorded workflows' screens are --final). It plans the set in `clone/private/task_plan.md`, sends one `bench-clone:task-builder` per task (at most 3
at a time) and one `bench-clone:task-critic` over the
set, and runs the task checks. Every task follows the task standard:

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

More detail:
- Hidden metadata (never shown to the agent): `metadata` = settled_outcome, outcome_basis, what_makes_it_hard,
  deciding_facts (2+, each with its screen), options.
- Task ids name the work (`update-shipping-address`), never a person.

## Evals: one per outcome the recording shows
- jmespath over `GET /__bench/state`, one per state change the work makes: each field filled (by value), each
  document attached, the decision or status, a note saved with every field its form asks for, the message sent to the right
  recipient, the item cleared. Check consequential actions both ways (taken when the goal wants it; NOT taken when the
  right answer is to hold back, joined with an outcome the run must produce, so doing nothing never passes).
- A decision is read where it is written: when a step types or picks the outcome, an eval reads the field the run
  writes it to (expected_value on the select, radio or status). Every other typed text or picked option the run
  stores is read the same way, from its own field. check_tasks replays each step with another option, another choice or other typed text,
  and a run that still passes every deterministic eval is RED.
- A record is identified by what only it has (its id where the state links it). A role or kind the goal fixes is
  checked on the field that records it (a status, a type, a primary flag), not by substring.
- A set (codes, attachments) is checked as a whole set, ignoring order, case and spacing.
- A number the app issues during the task (a reference, a confirmation) is the clone's own, the same from every reset;
  the eval compares the note with the field that holds it, never a literal from the recording.
- A look at a screen is never saved state and has no eval of its own: the read of a deciding fact is proven by the
  decision eval it settles and a rubric naming the fact. Opening a page changes nothing in /__bench/state
  (check_tasks reds a step whose drop changes saved state no eval reads: a run that skips it would still pass).
- Free text the agent writes (a note, a reason, a message): the goal says what it must establish (the decision
  and why), never its wording or the facts it carries. One `contains_value` eval per fact reads the stored field,
  lower-cased, for a short key term the record holds (never the decision); a field nothing reads lets any text pass, and an exact match of
  the whole text fails every other wording (check_tasks reds both). What the text must say or reason always gets
  `{"type": "llm_judge", "rubric": "<one checkable fact or judgement>", "points": <int>, "category": "<a short
  label, in your own words, for the kind of work it checks>"}`, one item per fact the record supports ("the note
  gives <reason>, not <nearest wrong reason>").
- Every jmespath eval also carries a `category` label of the same kind.
- The eval on the task's decision or main saved outcome carries `"points": 3`, others 1 or 2. Why: a run that gets
  the decision wrong must not score near full marks.

## Proving it
The full `python3 ${CLAUDE_PLUGIN_ROOT}/skills/validate-benchmark/scripts/check_tasks.py` shows no task RED: it replays
each golden path in the visible viewport, checks that the reset state fails the evals and that wrong runs fail (each
saving step left out, other text, the next option, the neighbouring same-named control, another record);
`task_lint.py .` findings are fixed if time allows; `check_tasks` reds a goal
that contradicts its record. Any task checker the request ships runs once, in the background, before DONE (stage 5). Formats:
`references/formats.md`.

The clone must not get worse than stage 2 left it (no task or golden path removed, no check from GREEN to RED).
