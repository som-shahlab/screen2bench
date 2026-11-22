# Stage 1: replicate the app and deliver what the request asks

Goal: a clone that, next to the recording, is the same app, plus everything the request asks for (a task per
decision the recordings show, README, status file).

You have `clone/private/brief.md` (screen types, workflow steps, given tasks, the seed's people), one file per type
(`clone/private/brief/T01.md`), contact sheets and a template
server. Formats: `references/formats.md`.

## Survey, design once, then the shell and seed through one unit and every type through builders in parallel
1. Survey. Read every recording's timeline sheets (clone/frames/<recording>/sheet_*.jpg: the whole video, in
   order) and the type sheets, many Reads per message, with the trace notes. The full-size frames on the survey list
   (one per workflow type) are the units' reads: build-shell opens one per type and each build unit every frame of
   its types. Open a frame yourself only where a sheet cannot settle a design question. Why: every image you read
   stays in your context for the whole build, and a lead that enters the fan-out with a full context pays for it on
   every later call. The hook refuses app-building writes until the list is read; it is printed by quick_prepare and
   by `python3 <plugin>/hooks/opening.py <project>`.
2. Design the whole app once, in one long think: every type, the shared shell, the data each list shows, the seed.
   Write `clone/private/layout.md` (header, logo, colours, nav, sidebar, tab strips, toolbars, density), with sizes and
   colours from each type file's "Measured on its frame" line, never from the sheets (a frame at about 60%).
3. First pass, in parallel: write clone/trace/screens.md yourself and commit; then run
   `python3 <skill>/scripts/draft_tasks.py <project>` (one draft per workflow recording in clone/private/drafts/:
   an input to the work table of clone/private/task_plan.md, never a task) and write each draft's golden steps with the control names the recording shows (the screen
   briefs quote the drafts' steps, so each unit knows which of its controls a task uses); only then run
   `python3 <skill>/scripts/fanout.py <project>` and do what it prints. You read sheets and coordinate; you do not
   write the first shell, the seed or the screens (a hook refuses your app-file writes until build-shell has
   committed; then the seed's completion, the units' questions and the shared shell items are yours, as below). Its first unit, `build-shell`, writes the shell
   (app/index.html, app/app.css, app/app.js nav and header, server.py) and the seed from layout.md and its brief,
   which carries the shell and seed rules; its stop runs the seed check and the privacy scans on its commit, and
   reads its last --pair run's top-band verdict on the committed tree (held once). Once it
   has committed, run fanout.py again: claim, then spawn every build unit in ONE message (`bench-clone:builder`,
   `run_in_background: true`). If the shell unit fails twice, fanout.py says so and the shell and seed are yours, as
   its brief says.
   Each unit reads every frame of its types at full size and copies exact strings from the brief files (the brief
   and clone/private/packets/<sNNN>/checklist.txt: the screen's text in reading order) into its own
   app/screens/g<k>.js. Each screen's code carries its type id (`// T07`). While they build, you complete the seed,
   then the work table of clone/private/task_plan.md from the drafts, their frames and the seed (each recorded change,
   the decision's options, the screens with deciding facts); the tasks are written from the plan by task-builders
   (write-tasks skill), once the screens they walk are committed, with each golden step's name copied from the live
   page. Apply each unit's questions as it reports; write STATUS.md once all have committed.
4. `quick_check.py . --fast` and curl smoke tests are fine anytime. reach.py and the full quick_check are refused
   until every type has code and every key frame is read; this stage ends there, and `stage.py` moves on by itself.

## What "the same app" means
- Every recorded screen type exists before any is polished, workflow screens first.
- Same regions in the same places and proportions, same colours, font size and row density, every tab, column,
  button and menu item in the recorded order with the recorded text. Icons are drawn (inline SVG or a glyph of the
  same shape, size and colour), never dropped.
- Each control is built as recorded: a dropdown whose open list the recording shows inside the page is
  an in-page list (a button that opens `role="listbox"` options).
- After a submit or save, the clone shows what the recording shows after it (the toast, banner or status, with its
  wording) and the state changes. Where the recording shows nothing, a recorded control gets
  that kind of control's standard behaviour (never a new screen or task).
- A screen the recording shows for one record is a screen type: build it once over the seed, routed by the
  record's id; every recorded tab works on every record (agents open any record, not only the filmed one).
- A tab panel holds the rows its frame shows; a recorded dialog stays an overlay on its page, never its own route.
- A second application the recording switches to (another portal or tool) is part of the clone.
- An agent reaches a screen the way the recorded user did: from `/`, by the click the recording makes (a list's
  record opens from the control in its row the recording clicks, within the first 720 px). The click sets the
  screen's route (a link's href or history.pushState); each screen type gets a line in `clone/trace/screens.md`.
- Seed: its rules are in the shell unit's brief (clone/private/fanout/build-shell.md); seed fields the units report
  are added by those rules. First-screen rows: references/formats.md.
- App-wide chrome that the recorded frames show on every screen (a global header or bar, a left nav) lives in the
  shared shell, never in a screen file. A builder whose frames show chrome the shell lacks names it as a question for
  the lead, who has the shell add it.
- At 1280x720 the header and toolbars keep the recorded line count: a wrapped toolbar moves every row below it.

## After the first pass: visual first
1 the fidelity review (references/fidelity_review.md: review_pairs.py, critics in parallel, apply every item); 2 the seed items; 3 the per-screen loop on every workflow screen (references/screen-loop.md); 4 then the reach run (reach.py, in the background while you build) and one anchor task per recorded workflow first (its recorded decision and side effects), each naming its workflow in `workflow`, then a further task only when it tests something no task tests yet (write-tasks skill; a variant never stands in for a missing workflow), end to end, in the request's format (formats.md), each shipped on `check_tasks.py --task <id> --ship` GREEN, with the full check_tasks in the background after the last task commit. Next on the scoreboard follows this order. README.md and STATUS.md (*Open questions*, *UNVERIFIED*) at milestones only.

When Done holds, write the line State: DONE in STATUS.md.
