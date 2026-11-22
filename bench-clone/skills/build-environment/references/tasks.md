# Tasks

One file per task, `clone/tasks/<id>.json`:

```json
{"id": "orders-1", "goal": "Work order R2. Review the order against the records it rests on and decide what should happen to it. Leave your decision recorded on the order, with a note that states the facts it rests on.",
 "start": "/", "seed": 7, "max_steps": 40, "origin": "create",
 "step_by_step": ["Open order R2 from the order list", "Open the Payment tab and read the payment status",
                  "DECIDING STEP: Open the Stock tab and read that the item is back-ordered", "Set Status to On hold",
                  "Type the note and click Save"],
 "evals": [{"type": "jmespath", "query": "orders[?id=='R2'].status | [0]", "expected_value": "on_hold", "points": 3,
            "description": "R2 is on hold: its item is back-ordered (Stock tab), so it cannot ship"},
           {"type": "jmespath", "query": "orders[?status_changed].id", "expected_value": ["R2"], "points": 1,
            "description": "R2 is the only order whose status changed (fails at reset: no order changed)"},
           {"type": "jmespath", "query": "length(orders[?id=='R2'].notes | [0]) > `0`", "expected_value": true,
            "points": 1, "description": "a note is saved on R2"}],
 "golden": [{"click": "R2"}, {"click": "Payment"}, {"click": "Stock"}, {"click": "Status"}, {"click": "On hold"},
            {"fill": "Note", "text": "Item back-ordered; payment cleared."}, {"click": "Save"}]}
```

The goal names the record, the kind of review and what to leave done, never the outcome, a value to type, a screen or the clicks (write-tasks standard, item 2).

Optional: `"clock"` (ISO time for this task; default: the config's `clock`).

Evals use this shape: `jmespath` with `expected_value` or `contains_value`, weighted by `points` (default 1). The score is passed points ÷ scored points. `llm_judge` evals are kept but skipped by the bundled scripts and left out of the score; only a harness that runs rubrics through a model scores them (see Port mode).

## Golden path

- Steps name controls the way an agent sees them, with five actions: `{"click": "<visible text>"}`, `{"fill": "<field label>", "text": "..."}`, `{"select": "<field label>", "option": "..."}`, `{"key": "Enter"}` and `{"scroll": <pixels>}` (+ = down, wheeled at the viewport's centre). Add `"nth": k` (0-based) when several visible controls share the text.
- A golden step has exactly one of those action keys and only its own extra keys (`nth`; `text` for fill; `option` for select). No "role", "hover", "drag", "x"/"y", "button", "wait" or "milestone" key: a harness cannot perform a step whose key it does not know, so `check_tasks.py` REDs the whole task file on one. Tell twin controls apart with `nth`, or better by giving the control its own text. A workflow that needs a context menu, a hover or a drag is walked through a visible control instead (an environment that declares extra `agent_actions` is out of scope for created tasks).
- **Targets.** A click names the exact rendered visible text of a visible control; a control with no visible text (an icon button) is named by its exact accessible name; a form control may also be clicked by the visible text of its label (the label and its control count as one match). `fill` and `select` name the field's label text. `nth` counts the visible matches in document order from 0, disabled ones included (they are visible).
- **One element under every reading.** A step must pick the same single element however a replayer reads it: by rendered text or by accessible name, with disabled controls counted or not, with matches grouped by control kind or not. An agent reading the screen has only the text to go on, so a step that depends on one reading is RED in the golden walk. A copy of the label scrolled out of view inside the target's own dialog or scrolling panel counts too, because an agent sees it once it scrolls there (copies in the target's own scrolling list or in another pane print a WARN, and `nth` counts the copies on screen) (a copy hidden only visually, transparent, clipped, off-canvas or inert, is a twin too: a locator counts it, so take it out of the tree with display:none or the hidden attribute). Fix it by giving the target a text no other control shares, never by an `nth` that only works under one reading or only while the copy is off-screen: no disabled twin with the same text before the target, no `aria-label` that differs from the visible text, no link and button sharing a text on one screen.
- **Names come from the live page.** Copy each step's name from `python3 ${CLAUDE_PLUGIN_ROOT}/skills/verify-benchmark/scripts/names.py --route <path>` (or `--task <id> --upto <n>` for the page the task's first n steps reach), character for character, never from frames or transcripts. It lists the names both the replay and the agents' harness find on the page, as they find them; copy only its usable rows. A recording shows the words a person reads, and a glyph drawn before a link or a required marker or colon on a label is part of the name the page gives. A control whose `aria-label` differs from its visible text, so that the replay does not find it by either (a button or link; a field's `aria-label` is its name), is listed as not usable with both names: fix the app (remove the `aria-label`, or make it equal the visible text) and name the visible text, never the `aria-label`.
- **When to write a golden.** Draft its steps into the task's `golden` before the first fan-out (the drafts in `clone/private/drafts/` that `draft_tasks.py` writes), from the recording's labels (the screen briefs quote them, so each screen unit knows which of its controls a task uses); once the screens a golden walks are committed, re-copy each step's name from the live page. Replay it with `check_tasks.py --task <id>` before committing the task, and name the result in the commit. A golden written before its screens exist is debugged one miss per full replay.
- **One owner per replay miss.** A miss in a task's replay (V2) is fixed in one place, by the unit that owns the task (the repair unit `fanout.py --repair` routes it to). The golden moves to the live page's name; the app changes only when the recording shows the app is wrong. When the lead and a fix unit both answer one miss, from opposite ends, each change undoes the other.
- `select` is only for a native `<select>`. A native select's option list never appears in a screenshot. A control whose choice the agent makes is built so its options are drawn on the page once opened, as the recording shows them when it opens the list (a screen recording captures the open list; a screenshot of a native select does not). The goal never names its options, and never the one the record leads to. An in-page (custom) dropdown or choice list is a click on the field, then a click on the option; never type an option and press Enter to pick it.
- A control below the fold is scrolled to before it is clicked, so lay a page out as the recording does, however long.
- It starts at `start`, never jumps by URL, and its final state must pass every eval. `walk_golden.py` performs it at screen coordinates.
- Gestures: each click, key or scroll counts 1; each `select` counts 2 (open the field, pick the option); each `fill` counts 2 (click the field, type).
- Length: a created task is its whole recorded workflow, from the first step to the last saved change (the example above is cut short); `check_tasks.py` (V15) warns when a workflow's tasks stop before the last recorded step that names a control. Size is the work's own (write-tasks standard, item 6): the recorded steps plus the lookups its decision rests on. The request's own numbers (golden actions, evals) are reached with real lookups and the checks the work needs, never with repeats or padding; a faithful task that stays shorter ships, and STATUS says why (task_lint's length line is a WARN). A ported task keeps its upstream length.

## Milestones (optional)

Off by default and never part of DONE: write them only when the user wants per-step episode analysis (`${CLAUDE_PLUGIN_ROOT}/skills/verify-benchmark/references/optional-tools.md`).

## Step caps

- **create:** `max_steps` is at least 2 × the golden gestures (below); a tier floor agreed with the user may raise it.
- **port:** `upstream cap × (clone golden gestures ÷ upstream golden gestures)`, rounded up, both counted by hand from golden paths. Never one flat cap: ports needed 1.6–2.1× the upstream gestures. The changed cap is a deviation from the baseline: list it next to every parity number.
- For a created task, `max_steps` is at least twice the golden actions, counting a select or a fill as two (open the field, pick the option; click the field, type), so an agent that needs a second look still fits.
- `walk_golden.py` is RED when the golden path uses more than 80% of the cap.
- Harness quirks change caps silently (some double them in screenshot-only mode). Confirm the cap in the running process's arguments.

## Port mode

The point is scores comparable with the source benchmark. Port applies only to input tasks that carry evals (config `"task_source"`: their directory); the checks infer it. Goals without evals are authored: write evals by Create mode.

- **Copy each upstream task and add what the clone needs:** `start` (from the upstream start URL), `seed`, `tier` (optional, from its difficulty), `max_steps`, `golden`, `"origin": "port"`. Keep `id` and `evals` (order and every field) byte-identical; `goal` verbatim except identifiers (alias map). If the clone cannot express what a goal needs, the task is infeasible as recorded: tell the user, don't reword it.
- **Hints** live in the harness, not the task. Translate navigation words only (a tab name → the clone's label), stay within 1.2× the upstream length, and never include an answer value. The bundled runner sends no hints.
- **Same starting credit:** `walk_golden.py` prints which evals the reset state and a navigation-only walk already pass. These must be the same evals the original app credits in the same states; check the original once by hand (and, with access to it, compare agent ranks: verify-benchmark step 4). Extra credit at the start inflates partial scores.
- **Parity needs both arms on one harness and one scoring setup:**
  - Run the clone through the baseline's harness (point it at the clone's `base_url`), or re-run the original through `run_episode.py`. Never compare a `run_episode.py` score with a number from another harness.
  - Rubrics: score them on both arms with the same rubric model, or compare only the `jmespath` evals on both arms. State which.
  - Match every other setting: model, observation mode, message history, max tokens, time limit. List each deviation (step caps, translated hints) next to the number.
- **Any task scoring above its baseline is investigated before anything is reported:** a leaked answer, a shortcut, an eval that credits arriving on a page.
- Report tasks used as recorded separately from tasks whose hints were translated; never pool them.

**Hybrid:** each task follows port rules if ported and create rules if created; `origin` says which.

## Create mode

Created tasks are only as good as their evals.

The lead plans the set in `clone/private/task_plan.md` (write-tasks skill): a work table per recorded workflow, then one entry per task. The `draft_tasks.py` drafts in `clone/private/drafts/` feed that work table; they are never tasks. Task-builders write the tasks, one per plan entry.

1. The entry's task-builder writes the golden path and `seed` (a `tier` is optional): the recorded steps plus the recorded lookups the decision depends on, and `step_by_step` in plain words.
2. The same task-builder writes the goal and evals per the write-tasks standard, from the golden path, the state after a seeded reset (`curl <base_url>/__bench/state`) and the trace:
   - the goal never states the outcome, the options, a deciding value or the clicks;
   - one eval per outcome that lands in state, with concrete expected values from the seed;
   - one eval per saved value (each field of a saved note, decision or form), each failing on the reset state and carrying a `description` of what it checks on which record; the eval on the decision or main saved outcome carries `"points": 3`, others 1 or 2;
   - free text the agent writes (a note, comment, reason, message body) is never given in the goal: the goal says what the text must establish (the decision and why), never its wording or the facts it carries: the agent finds those on the screens. Grade it by one eval that it exists, one contains eval per required fact (a short key term or value the record holds, case-folded; never a word only the agent composes) plus one llm_judge rubric per element the text must contain (each deciding fact it names, the reasoning; never a single catch-all rubric, task_lint TL10), never by an exact match of the whole text (copying the goal would pass it; `check_tasks.py` REDs an expected string of 20+ characters and 8+ words that the goal holds, and an exact match of typed text of any length that no goal, reset state or screen holds);
   - evals that check the whole set where it matters (`orders[?status=='sent'].id` equals `["R2"]`), so a mass edit, wrong record or doubled action can't pass; every typed entry is read, normalised (digits only, case folded). An unchanged-records eval is always joined to the outcome (this record having changed, never the chosen option), so it fails at reset;
   - `"origin": "create"`.
3. Admission, once the task's screens exist: `check_tasks.py --task <id> --ship` GREEN for the one task (golden passes; doing nothing, navigating only, and every wrong run fail), then the full `check_tasks.py` after the last task commit. The task-critic tries to satisfy the evals without doing the task: wrong record, half-filled form, just opening the page. Any success is an eval defect, saved under `clone/counterexamples/`.
4. Repair until it passes: a task is fixed in place (its record, golden or evals), never dropped.

**Tiers (optional labels):** every created task follows the write-tasks standard: the goal never states the outcome, lists the options or gives a deciding value; a structured value no screen shows (a caller's reference) is named; free text is only described, never worded. Tiers differ in what the agent must find: easy = one recorded flow whose 2+ deciding facts sit on one or two screens; medium = facts on several screens (find the value, choose the record); hard = adds a trap the recordings show (an exception path, a mismatch to notice, a cancel and correct), only in a novel task (a flow task keeps the recorded result).

**Variety comes from seeds,** not new screens: vary the record (flow tasks) and the work (novel tasks) within recorded screens.

## Common defects in created tasks

Write each task against this list; `check_tasks.py` REDs every item a script can see.

1. **Replayed before its screens existed:** a golden replayed against screens that are not built yet fails at the
   first missing control. Draft the golden before the fan-out (see "When to write a golden"), but write a workflow's
   tasks in `clone/tasks/` and replay them only once the units that build its screens have committed: re-copy each
   step's name from the live page, then run `check_tasks.py --task <id>` in the background.
2. **The golden never reaches a screen:** every recorded screen must be reachable by the actions an agent has. Every
   screen a golden visits is linked from the screen before it on every seeded record the task uses.
3. **Two visible controls with one name:** an agent cannot tell which one a step means. Give the control a distinct
   label the recording shows; an `nth` only when the step picks the same element under every reading (Golden path).
4. **The eval expects the label, the app stores a code:** the screen and the state can say different things. Write
   expected values from the golden run's end state (`curl <base_url>/__bench/state` after the walk), never from
   the screen.
5. **A choice the agent cannot see:** a task is solvable only from what the agent is shown. Every option the golden
   picks is read from the record on a screen before the step, and the control shows its choices on the page (a
   native <select>'s list never shows in a screenshot: draw it on the page once opened). The goal never names the
   options: naming the right one decides for the agent, and listing them all hands over the choice set.
6. **A fragment of the workflow:** a task is one recorded workflow done end to end. Do every field the recording
   fills, its decision and its save.
7. **A field no eval reads:** a run with another option or other text at that step must fail. One eval per field
   the golden sets; free text gets a rubric per fact it must state and a contains_value per fact (a short key term the record gives, never the whole text).
   Where two controls share a name, an eval tells the golden's pick from its neighbour (it reads which item changed,
   not only how many). When the goal gives a value to type (a caller's reference no screen shows), only one field on the screens may fit
   it; the goal never names the field, screen or control (write-tasks standard, item 2).
8. **An eval stricter than the goal** (exact sentence, one click order): an agent that does the task correctly
   another way fails it. Check the phrase the goal or record gives (contains_value), accept clicks in any order.
9. **step_by_step out of step with the golden:** a reader cannot follow a line that covers many actions. One line
   per one to three golden actions, in order, each naming the screen and the exact control label.
10. **Checked only by a partial check.** DONE needs the full `check_tasks.py` GREEN on HEAD; a reviewer
    (`fanout.py --tasks`) writes wrong runs as `clone/counterexamples/<task>-<n>.json` (`"golden"` steps, `"expect":
    "fail"` or `"pass"`), which `check_tasks.py` replays: each must end the way it says.
