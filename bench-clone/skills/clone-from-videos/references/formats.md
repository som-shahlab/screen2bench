# Formats (solo build)

Formats only; what to build and why is in the stage text `stage.py` prints. `$N` = this skill's `scripts/`, `$V` =
`${CLAUDE_PLUGIN_ROOT}/skills/verify-benchmark/scripts`. Commit with `bash $V/commit_units.sh <name> <files and
folders you wrote>` (e.g. `app data actions server.py clone/trace`).

## The app
- Template server (`server.py`): `seeded_state()` loads `data/seed.json`. It serves `GET /api/state` and
  `POST /api/act {"type", ...}`, handled by `actions/<id>.py` with `ACTIONS = {"type": fn(state, body)}`. It already
  serves `/__bench/*`.
- The front end is yours. The template's `app/app.js` gives a router, `bench.screen({id, path, title,
  render(root)})` in `app/screens/<id>.js`, plus `bench.act(body)`, `bench.navigate(path)` and `data-nav` links. A
  single-page app in your own structure is equally fine, as long as screens.md lists a route per screen type and the
  server contract is kept.
- Keep the template's save helper (`bench.act` reads `r.ok` and the reply body); never replace it with a bare
  `fetch` whose reply nothing reads: a failed save then goes unnoticed and the request stays open, which slows every
  scripted step.
- A screen type is one page or tab: build it once, route it with a parameter (`/patient/:id/orders`), and it opens
  for every record in the seed, as the template's `screens/item.js` does.
- Every control has an accessible name: its visible text, or an `aria-label` only on a control with no visible text
  (an icon button). An `aria-label` never differs from the visible text, and a link and a button never share a text on
  one screen: a golden step must name one control however it is read.

## clone/trace/screens.md
At least one line per screen type: `s002 | /patient/P2/orders | one-line description`. The id is one of the type's
`### sNNN` screens; the route is a concrete example with a seeded record's id, which the compare, reach and replay
checks open. A tab or dialog state gets its own URL, and opening that URL shows it (the tab selected with its own
content, the dialog open over its page). A recorded variant of a page (the same tab in another state) is a seeded
record in that state, not a new line.

## data/seed.json
The seed lives in data/: its records in data/seed.json, which seeded_state() in server.py reads (a generator, if any, is data/make_seed.py); never a seed module outside data/. It holds one JSON object; its top-level keys become the state, except `app`, `seed` and `today`, which the server sets itself: a scalar there is replaced by the server's value, and a record set (a list or object) under one of those names is refused.
Every record the screens show. People: the brief's list (recorded people in order, then extra rows), copied exactly.
First screen rows: the rows the first screen lists match its recorded screen in every non-identifying column (the
column set and order, each column's format, the rows per page, the status and type values), while every
identifying value (names, numbers, every date tied to a person) is invented. Why: the first screen is the one an agent
sees first, so rows of another shape make it read as a different screen from the recorded one.
Recorded records keep their surrogates. Filler rows (records no recording shows) reuse a small pool of synthetic values
per identifier field rather than drawing a fresh one per row: at most 2 invented dates per birth-date field (and per
death-date field), shared across the filler rows. Why: each fresh invented date is one more chance to equal a real
person's date of birth, and no scan can see that, since the real one was never recorded; above 3 distinct invented
dates in one such field quick_check's `seed` step warns, and the shell unit's stop and any later unit commit that
changes the seed are held on it once (then it is a WARN in STATUS.md). Each pooled date differs from every date a task record
carries, so a task that finds a person by date of birth still matches one record, never a filler row. Organisations: neutral names you invent. Long tables: a short `data/make_seed.py` run once. Every record carries the
sub-records its screens show (flags, codes, attachments, notes, history); quick_check's `seed` step reds a sub-list
empty on one of the first 3 records while another record fills it, and a row whose sections are all
empty (a stub record) on any row; every row's record is filled from the recorded ones by one function. A record a
recording shows with a section empty, or whose task needs it empty, carries `"_empty_ok": ["<field>"]` (one of
the first 3 rows per field at most; more stay open). Facts only the evals may see (which item is required, the right choice) go in keys starting with
`_` (`"_required": [...]`): `/api/state` drops them; evals read them on `/__bench/state`. An action the tasks
grade is recorded in the state by the app; a page view, an opened tab or a recent list is never recorded (a state
change no eval checks lets a run that skips that step end differently and still pass).

## Task: clone/tasks/<id>.json
Every check reads tasks there; when the request names another folder, link it (`ln -s clone/tasks tasks`). The id
names the work (`update-shipping-address`), never a person: ids reach file names, logs and results.
`{"id", "goal", "start": "/", "seed": 0, "max_steps": 20, "origin": "create", "workflow": "wf-<name>",
"step_by_step": ["...", ...], "golden": [STEP, ...], "evals": [EVAL, ...], "expected_answer": "...", "answer_frame":
"<frame id showing it>", "rationale": "..."}`. `max_steps` is at least twice the golden path's gestures (a fill or a select counts 2; check_tasks V1). `workflow` names the recorded workflow the task covers (a `wf-` key of goals.json, or a workflow line of the brief); the scoreboard and work list match tasks to workflows by it, and a task without it is matched by count. Tasks given
in the brief keep their goal exactly as written.

A STEP is one gesture, naming a control exactly as shown: `{"click": "Save"}` (`"nth": 1` for the second visible
control with that text), `{"fill": "Phone", "text": "555-0100"}`, `{"select": "Category", "option": "Billing"}` (a native
`<select>` only; an in-page dropdown or choice list is a click on the field, then a click on the option, never typing
the option and pressing Enter), `{"key": "Enter"}`, `{"scroll": 600}` where the recording scrolls. No other keys:
no "role", "hover", "drag" or "x"/"y". `max_steps` is at least twice the golden actions, a select counting as two.

An EVAL is `{"type": "jmespath", "query": "<over GET /__bench/state>", "expected_value": <json>, "description":
"...", "category": "..."}`; for a substring or member, `"contains_value"` in place of `"expected_value"`. Whole-set
checks: `sort(x[].id)` equals the exact list. Typed text: `norm(field)` against a lower-case value (`lower()` and
`norm()` exist). A rubric item is `{"type": "llm_judge", "rubric": "...", "frame": "<frame id>", "points": int, "category":
"..."}`: the replay skips it and the harness's rubric model scores it. Frame ids are the keys of clone/frames/*/ocr.json;
check_tasks reds a value the cited frame does not show.

## What the replay reds (walk_golden, in every full check)
- The reset state must fail every eval (the empty floor): each eval needs an action. A NOT-done check passes on the
  reset state, so join it with an outcome the run produces: `length(x) == \`0\` && <outcome>`.
- An empty state `{}` must fail every eval: anchor each check on its record existing.
- Clicking only the golden path's links and tabs must not pass an eval (that credits page arrival).
- The golden path's final state passes every jmespath eval; the golden needs at most 80% of `max_steps` gestures.
- Typed text: a value checked with `contains_value` is lower-cased and the query uses `lower()` or `norm()`; a set is
  checked whole (`sort(x[].id)` against the exact list).

## How the replay reads a golden step (walk_golden; `python3 tools/contract.py golden <id> <url>` runs it)
- A click names the exact rendered visible text of a visible control, as a whole string, case-sensitive (surrounding
  spaces ignored); a control with no visible text (an icon button) by its exact accessible name; a form control may also
  be clicked by the visible text of its label (label and control count as one match). fill and select name the field's
  label text.
- Visible matches count, disabled ones included (they are visible). More than one without `"nth"` fails as
  ambiguous, except that when exactly one of them is enabled and the rest are disabled twins, the step resolves to the
  enabled one with a WARN (give the disabled twin other text if an agent could take it for the target); `"nth": k` takes the k-th visible match in document order (from 0). Copies scrolled out of view inside a
  scrolling dialog or panel count too, as an agent sees them once it scrolls that panel. When every copy sits in one
  scrolling panel (a long form with Save at its top and its bottom), `nth` counts them all, in view or not, in document
  order: the bottom Save is `"nth": 1` before and after scrolling. Otherwise `nth` counts the copies on screen, and a
  copy scrolled out of view inside the target's own dialog (or, outside a dialog, its scrolling panel), in a scrolled
  part the target is not in, fails as ambiguous unless the `nth` picks the same control whether or not it is counted
  (a footer Save beside a Save scrolled out of the dialog's body). Copies in the target's own scrolling list (rows each
  with an Open button) or in another pane only print a WARN. Copies under display:none, [hidden], aria-hidden,
  visibility:hidden or a closed dialog are out of play. A copy hidden only visually (opacity 0, clipped as sr-only,
  moved off-canvas), inert ones included, stays in the accessibility tree and a locator counts it, so it is a twin and
  the step is RED: take it out of the tree (display:none or the hidden attribute; inert is not enough), remove it, or
  rename it. A step must pick the same single
  element read by rendered text or by accessible name, with disabled controls counted or not, grouped by control kind
  or not; otherwise it is RED. Fix it by giving the target a text no other visible control shares (no disabled twin
  with that text before it, no `aria-label` unlike its visible text, no link and button sharing it), never by an
  `nth` that works under only one reading. A target under 16 px or covered by another element fails. A page control (not a form field) that is
  less than half on screen at 1280x720 is one an agent does not see: the agent-view check reds it unless an earlier
  step scrolls as the recording does.
- Each gesture is a real mouse or keyboard action at the target's centre. `fill` clicks the field, selects its text
  and types it key by key, as an agent does: a field whose key filter, mask, maxlength or handler leaves other text
  than the golden's prints a WARN (the field must accept the text, or the golden types what the field keeps), and a
  native date, time, month, week or datetime-local input is RED (it splits its value into segments, so typed text
  does not fill it: use a text field that takes the text as typed). `select` is for a native `<select>` only and names
  the option by the label it shows, never the value behind it (a custom list is a click on the control, then a click on
  the option). `{"scroll": dy}` turns the wheel dy px at the viewport's centre (+ = down).
- An eval runs its jmespath `query` on `GET /__bench/state` (`_` keys included); a missing path gives null.
  `expected_value` passes on a deep equal (numbers by value, `true` also matches "true", lists in order);
  `contains_value` passes when the value is a substring of the result string or a member of the result list. A task
  passes when every jmespath eval passes.
