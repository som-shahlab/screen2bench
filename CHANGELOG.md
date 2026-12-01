# Changelog

## 0.59.3

0.59.2 with install notes that no longer assume a private repository; no instruction, hook, script, check or
threshold changes.

- `README.md` and `bench-clone/README.md` drop the note on installing while the repository is private and say how to
  install from a local checkout.

## 0.59.2

0.59.1 with two names changed to the ones the paper uses; no check or threshold changes. The paper's results were
produced by 0.59.1 (tag `v0.59.1`), under the old names. The README's two diagrams are now the paper's final figures.

- The `verify-benchmark` skill is now `validate-benchmark` (`/bench-clone:validate-benchmark`, scripts under
  `skills/validate-benchmark/scripts/`), and the `verifier` agent is now `validator` (`bench-clone:validator`).
  Hooks, workflows, briefs and docs use the new names.
- A build started on 0.59.1 does not count a `verifier` it already ran, and its briefs name `bench-clone:verifier`,
  which no longer exists: start a new build. In an existing project, re-run `git_hooks.py install` so its git hooks
  point at the new script path.

## 0.59.1

0.59.0 with three checks fixed to report what is true; no builder instruction changes. Found by auditing live builds of
0.59.0, whose reach walks, type strings and parameter routes reported working screens as missing.

- `reach.py` walks a server of its own, started from the working tree (the `--base-url` server when none starts), so a
  restart of the build's server cannot cut the walk. A walk whose server or browser dies part-way is a partial walk
  (`server lost:`), read like a timed one, and is not reused; the scoreboard reads `server lost:` as a cut walk.
- `holds.type_strings` reads the brief's measured labels whole, so the colour text between two labels is no longer a
  required string. A label with an apostrophe is read whole; one over 60 characters is a body line and is not required.
- `compare_sheet.py` reads `/__bench/state` with the `X-Bench: 1` header the server requires, so `:param` routes resolve
  to seeded records.

## 0.59.0

0.56.0's behaviour (development 0.53.20, the tree frozen for the previous draft of the paper) with the personal-data hiding removed:
recorded values ship verbatim. 0.57 and 0.58 were development versions and were never released.

Deliberate behaviour changes: the DONE hold reads the gates result (server, check_env, ship) where it read the privacy
gate; "data value" is no longer a critic close reason; the privacy-reviewer item and its DONE reason are gone; screen
segmentation compares values as one token.

Removed:
- Replacement data: `surrogates.py` (surrogate map, alias map, date shifts, Safe Harbor rules, org and brand pools),
  `scrub.py` (recorded values swapped at every commit, the project date shift) and `privacy_fix.py`. The spare people
  for rows no recording shows stay, unchanged, in `extra_rows.py` (`clone/private/spare_people.json`), listed after the
  recorded people as `extra row:`.
- Scans: `deid_scan.py` term and fuzzy matching, `carry_over.py`, `brand_scan.py` (+ `brands.txt`) and
  `served_scan.py`, with their harvesters and word lists moved unchanged to `words.py`.
- The `privacy_gate` step and `privacy_gate.sh`. The hard gate is now `ship` (`ship_check.sh PROJECT [--fast]`, same
  output and log format, `clone/evidence/ship-<HEAD>.log`): a tracked never-ship path, an image identical to a
  recording frame, and 0.56.0's secrets scan (tree and history), all three kept from 0.56.0.
- The personal-data file, `real_people`, the pd draft (`pd_draft.txt`; prep's done marker is now
  `clone/private/packets/index.json`) and masked packets (`<PD>`); prep writes `clone/private/record_terms.json`, which
  the interface-text checks still exclude, as before; quick_prepare's intake-config fold.
- The commit hooks' scrub, term scan and carry_over; the pre-commit and commit-msg hooks keep only 0.56.0's `sk-ant-`
  key refusal.
- The brand and orgword holds, the privacy DONE hold (replaced in its slot by the gates-on-HEAD hold), the privacy
  guide, the pd-draft guard, the seed check's invented-date pool, the subagent pool text and the shell unit's privacy
  scans.
- The `phi-reviewer` agent, its fan-out brief, the `--privacy` unit and the worklist reviewer item.
- Every instruction to hide, invent, mask, shift, alias or neutralise a recorded value (the neutral logo wordmark,
  document bodies written new, first-screen identifying values invented, port goals through the alias map, STATUS.md
  without names). Each now reads: copy every recorded value exactly as the frame shows it; invent only rows that no
  recording shows; extra rows go after the recorded rows.
- The critics' "data value" close reason: a recorded value the clone shows differently is now a fidelity item (rows
  added after the recorded ones and task-seeded records are not defects).
- The plugin and marketplace descriptions drop "de-identified".
- Requirements: poppler (`pdftotext`, `pdftoppm`) is no longer needed. Without an OCR engine, recording processing
  and the text and fidelity checks stop with an error.

## 0.56.2

Documentation, metadata, CI and two tests only; behaviour is identical to 0.56.0.

- README figures are the paper's own: the three-stage pipeline, the architecture, the original / plain / plugin
  screens of each application, and a generated task. They replace the drawn diagram. Images live in `docs/images/`.
- README follows the previous draft of the paper: 63 wins, 7 ties and 2 losses of 72 (check strength is the share of
  entered values read, 8/4/0); three stages; the shortfalls table as the paper states it (plain builds look at one or two
  screenshots of their clone and test each validator on its golden path and at most one usual wrong answer); the
  request and the shared limits, which every plugin build reached before all four completion criteria held.
- CI: `actions/checkout`, `setup-python` and `setup-node` move to their v7 majors (Node 24 runtime; GitHub
  deprecated Node 20 actions), and the workflow installs Node 22 instead of Node 20.
- Tests: `test_version_bump` skips in a copy without git history (a release tarball or `git archive`), as its message
  says, instead of failing; `test_049_m1` skips on Python 3.11 when the base walker it reads from history needs 3.12
  to parse (a full clone; CI's shallow checkout already skipped it).

## 0.56.1

Documentation and metadata only; no skill, agent, hook or script changes, so behaviour is identical to 0.56.0.

- README (repository root and `bench-clone/`): the plugin's five skills (`write-tasks` added), its six agents plus the
  optional `phi-reviewer` (`task-builder` and `task-critic` added), every hook with the events it runs on, the main
  check scripts, the paper version and its provenance, and the tests that skip without private data (the reference
  checker variable no longer exists; `BENCH_CLONE_DRIVER` gates one check in `tests/test_holds.py`).
- The project is named Screen2Bench, as in the paper; the plugin package stays `bench-clone`.
- `homepage`, `repository` and CITATION's `repository-code` point at `som-shahlab/screen2bench`.
- Which version the previous draft of the paper reports: its results came from the fourth scored round, whose tree
  0.56.0 matches. The 0.52.0 entry below and PROVENANCE.md said 0.52.0, which was scored for an earlier draft; both
  now say so.

## 0.56.0

0.55.0 plus the fixes for its two known issues and two wording changes; nothing else from the later development
versions. Behaviour is identical to the tree frozen for the fourth scored round (development 0.53.20: every skill,
agent and hook AST-identical with docstrings aside, other files byte-identical; plugin.json and README aside). The
previous draft of the paper reported that round.

- The scaffold commit adds the workspace's `tasks` link (only the link, never a given tasks folder), and the guard
  refuses moving, unlinking or replacing it; creating a missing link stays allowed.
- check_env renders `/` first on every run and holds a RED when a route serves the template router's "Page not found"
  fallback.
- Task standard (hooks/guides.py, quoted word for word by write-tasks, both task agents and stage-3): a workflow's task
  asks for every entry and side effect the recording makes, never fewer, with the record found as the recording finds
  it; the deciding fact is never a label or status that already shows the answer; a value the recorded work copies into
  another field gets one eval against the generated value; up to 3 flow tasks on other records whose facts lead to the
  recorded result are not copies; a written task is repaired in place, never deleted to make room for a new one.
- Advice rows end in "(the task stays checkable)"; model-facing text names no evaluation column, and the fan-out
  brief no longer mentions a crawler.
- Tests: 11 new test functions (tests/test_05313_c18_fixes.py); stale assertions updated.

## 0.55.0

The clean2.12 line (development 0.51.4 to 0.53.2) on top of 0.53.0. Behaviour is identical to the frozen tree scored
as the third plugin version (`plugin-c217-0532-frozen`: every skill, agent and hook AST-identical with docstrings
aside, other files byte-identical; plugin.json and README aside). Scored with one build per app (Claude Haiku 5.5,
medium effort, $15 and 180 minutes per plugin build; the no-plugin builds had $12 and 120 minutes) against the
paper's no-plugin build and two further no-plugin builds, with the same frozen scorer. It wins 19, ties 0 and loses 2
of 21 comparisons against the paper's no-plugin build, and 54/4/5 of 63 against all three. The changes were designed
after seeing these apps' results (in-sample); n = 1 build per app.

- Task system v2: a write-tasks skill with a worked example, task-builder and task-critic agents, and one task
  standard (hooks/guides.py) that the skill, both agents and the stage-3 reference quote word for word. Each recorded
  workflow has an anchor task that runs it end to end with the recorded result, plus flow tasks on other records whose
  facts lead elsewhere. No fixed task count. A task of under 15 counted golden actions does not ship.
- task_lint TL1-TL23: length, a goal that walks the path or gives the answer, one decision eval not in the goal,
  options listed in the goal, metadata, copies, a record read by list position (TL21), unchecked typed values (TL22),
  and others. Rules that leave a task checkable are advice (WARN); a RED holds a unit's ship check and DONE.
- walk_golden: a decision step that can be left out while the run still ends in the golden end state is RED; a wrong
  decision that still scores 60% or more is RED; decision-button variants are tried first.
- Task units ask for the records they need (`seed:` lines) and run again; the SubagentStop hook saves a unit's,
  the task critic's or the verifier's final message as its report when it writes none.
- Privacy: carry_over reads recorded short ids as a numbering scheme and makes every invented phone or fax number
  RED by construction; brand names are drafted from the recordings into the project's list (brands.txt ships empty);
  one-word organisation names copied into seed data hold a stop. The privacy gate also reads the served pages (hidden
  text, attributes, frames, URLs, linked documents), and an unread start page is RED.
- The click-reach crawl and its hold were added and then removed within this line; reach.py is as in 0.53.0.
- guard and look_guard fail closed on shell expansion inside heredocs and quotes.
- Tests: one stale assertion updated (a length WARN names the recorded lookups, not the view flag).

### Known issues (found by building with this version; fixed in 0.56.0)
- The scaffold commit leaves out the workspace's `tasks` link. A build can move it away as stray work, and then a
  grader reads no tasks.
- Nothing checks that a recorded screen is registered at `/`. A build that removes the template's home screen serves
  the router's "Page not found" there.
- A twin click that only reorders a saved list is reported with advice no eval change can satisfy.

## 0.53.0

clean2.9 and clean2.10 on top of 0.52.0. Behaviour is identical to the frozen tree scored as the second plugin version
(`plugin-v0513c210-frozen`: every skill, agent and hook byte- or AST-identical; plugin.json and README aside).
Scored with the same pins as 0.52.0 (two builds per app, same no-plugin build, same frozen scorer), it lands level
with 0.52.0 overall: better on appeals and denials, slightly weaker on prior authorization task preference. The
clean2.9 round was void (a network outage cut its builds at about minute 78 of 120), so clean2.9 was scored only as
part of clean2.10. The changes were designed after seeing these apps' results (in-sample); n = 2 builds per app.

- Task inventory: an option keeps no task only with a named screen fact (`none (not-shown | disabled | fixed | twin |
  unrecorded): ...`); a reason about what the seed holds asks for the record to be added. At most 10 tasks a build.
- Free text is described, never dictated: the goal names the facts a note must carry, graded by one contains check per
  fact plus a rubric. check_tasks REDs an eval string of 8+ words the goal gives word for word, and one that neither the
  goal, the reset state nor a screen before its step holds.
- privacy_gate's rendered_text step starts the clone's server on its own port and scans the rendered screens and reset
  state with the build's terms; RED at DONE when it cannot run.
- carry_over REDs a payer or vendor name made only of dictionary words: a capitalised phrase of 3-4 words that a shipped
  note names, two or more frames show, and no other shipped file holds is RED on the note line; a seed organisation
  field (now including `coverage` and a name key inside a list of payers) whose 3-4 dictionary-word value a frame shows
  whole is RED. Generic domain phrases and document or screen titles are excluded.
- An inventory line that excuses an option a recorded select or list shows ("no recording chooses it", "same as above")
  is no screen fact: the option gets a task.

### Known issues
- carry_over's note-phrase rule reads the current notes only: a phrase a note dropped is not searched in older commits.
  A dictionary-word name that sits only in app source as a string literal, or that one frame alone shows, is not caught.
- The plugin's guard can refuse a helper's command that runs no git (a `$` line inside a python or node heredoc) and
  can read a `>` inside a quoted argument as a write; each costs the build a retried command.
- The task-set judge used in scoring is position-biased; task preference remains the weakest scored row.

## 0.52.0

The 0.51.3-clean2 line up to clean2.8: the version whose builds were scored for an earlier draft of the paper (the
previous draft's results came from the tree that 0.56.0 matches; the final paper's from the tree that 0.59.1 matches).
Behaviour is identical to the frozen tree the scored builds ran (`plugin-v0513c28-frozen`): every skill, agent and
hook file matches byte for byte, or by AST for Python files (comments and docstrings aside); only the plugin.json
description and homepage and the plugin README differ. Scored builds: Claude Haiku 5.5, medium effort, $12 / 120 min
caps, two builds per app on the three HealthAdminBench apps against a no-plugin build with the same pins, scored by a
frozen scorer the plugin never reads. The changes were designed after seeing these apps' results (in-sample); n = 2
builds per app.

- Clean-room pass: the shipped brand list holds no names, comments and docstrings carry no build-specific facts, the
  golden walker names a label-wrapped field by its accessible name.
- A confirmation notice the recording shows after a record action is a step of the trace, so a draft keeps it.
- The task count comes from a STATUS.md task inventory: one line per option of a recorded decision control (and per
  kind of record whose work makes the agent choose another value), one task per line. A counted task runs 10 or more
  golden actions.
- A decision's goal never hands over the answer: a native <select> goal lists every option the control offers.
- A capped run with no resume left is not ended by the per-segment cap on held stops until its early room is over
  (those stops ended builds 30-40 minutes early with no DONE line).

### Known issues
- A payer or vendor name made only of dictionary words, or stored under a seed key the organisation rule does not list
  (for example `coverage`), can pass carry_over.
- The task-set judge used in scoring is position-biased and sees one reference set on two apps; its row moves between
  builds of the same tree.
- A build can still reach its time cap without writing its DONE line (one of the six scored builds did).

## 0.51.3

A fairness cleanup of 0.51.2 plus the task-coverage changes of the 0.52 development build. PROVENANCE.md lists what
each change removes or keeps and why. Tested in one development build of this commit on the development app (Claude
Haiku 5.5, medium effort, $12 / 120 min caps): it launched 4 critics, 1 verifier and 1 privacy reviewer (0.51.2's
stored build launched no critic and no privacy reviewer), wrote one task or more for every recorded workflow, and
stopped at the 120-minute cap before its close-out (one task check was older than its last screen edits).
That build was the third paid development build of the 0.51.3 line: the first lost the task-quality judge to one default
build, tied or won task validity and tied rigor, the second lost task validity and rigor to both default builds
(its three tasks failed a by-name step replay; see Known issues), and the changes made after each are listed in
PROVENANCE.md. Its pre-registered mechanism list was FAIL, as for 0.51.2's build: the critics' output files could not
be tied to screens by the reader (item 2 INVALID), while every other item passed. n = 1, on the development app.

- Removed task checks that were copied from, or tested to agree with, an outside task validator: the opposite-decision
  wrong run, the values-told check (A16), the value-provenance check (A11), their differential tests, and every
  model-facing mention of that validator. `validate.py` runs a task checker only when the request names its path
  (`--checker PATH`).
- The fresh-context agents are asked for. In three development builds no critic ran: one unread key frame kept the
  first pass from opening, so the fidelity review never armed and the close-out never named it. The review now arms
  once every recorded type has code (an unread frame no longer holds it back), a reach walk, full check or
  `fanout.py --fix` waits for it, and it lets go only at 80% of the spend cap (was 50%). The hooks count each launched
  critic, verifier and privacy reviewer; work-list item 5 shows which ran and the exact call for the next, on the
  session card, after every compaction and at every stop; the session card names the four agents and when each runs;
  the close-out waits (capped, as before) for one privacy reviewer and, once tasks exist, one verifier. A privacy
  reviewer runs in the background like the other agents.
- A task is parked only when, as written, it cannot be done or cannot tell doing from not doing (V1, V2, V3, V10,
  V11); every other RED holds the build without parking the task.
- Reach judges only the fold: a screen reached through a later row of a list, or past a sign-in that needs typing,
  counts as reached. The deep-row and typed-sign-in REDs, their hold and their texts are gone.
- Task drafts keep the first value of each labelled control and each picked option of a workflow recording, and an
  attach dialog becomes an attach step with an eval stub; V15b names a created task set that drops a recorded attach
  or a field its own draft held (waivable in clone/private/not_in_task.txt with a reason).
- The fix pass (`fanout.py --fix`) also covers screen types that were never scored.
- The privacy reviewer is due once the fidelity review closes, not at DONE: a build that runs to its finish line
  has the DONE hold lifted, and the review left for last was dropped.
- `dead_controls.py --inert` also probes a bold link-coloured value in a label/value pair (it skipped any bold one):
  a bold value with no handler hid the recorded screen its field names. Still a WARN; the recording decides.
- `fanout.py --tasks` also prints the privacy reviewer's brief and spawn line once the fidelity review has closed and
  none has run (`--phi-review` prints it alone). In a development build the lead launched the verifier from that
  script's spawn line and passed over the privacy reviewer, which was one clause of the work list; the brief names the
  export of HEAD (the script makes it: a helper may run read-only git only), a port and a deliverable under
  clone/evidence (git-ignored, never shipped).
- Known issues: a golden walk names a `<select>` wrapped in its `<label>` by the label text plus every option, while
  browsers name it by the label words only, so such a golden can pass the walker and fail a by-name replay (fixed on
  the development branch, not in this release). Under a long checkout path (over about 130 characters) the session
  card splits earlier and one card test fails; it fails the same way on 0.51.2.
  From the release review (not fixed here, so the release stays the tested code): while launched critics have not yet
  written their diff files, work-list item 5 still says the critics are due, so a lead could launch them twice (the
  tested build launched each group once); V15b counts a recorded panel titled with attachments or uploads as an attach
  step, so a recording that only opens such a panel to read a document can make that workflow's tasks RED until the
  waiver line is written; a privacy reviewer or verifier launched as a general-purpose agent is not counted; the
  privacy reviewer's port (range start + 31) can meet build unit 11's (range start + 20 + k); one export folder is kept
  per reviewed commit.

## 0.51.2

Internal development build (not published). Fixes from the 0.51.1 test builds and reviews. Changes since 0.51.1:

- A recorded workflow with no passing task holds the finish. In a solo build, while a workflow has at least one task
  whose latest check failed on validity and no task of that workflow passes, the lead's stop and its `State: DONE`
  write are held with a pointer to `fanout.py --repair`. The hold lets go:
  - at the finish clock;
  - once 90% of either budget is used, or when there is no budget file;
  - when a person is present;
  - while a repair unit for that workflow runs, or once one has committed since the failing check;
  - after two failed repairs for the workflow;
  - after `State: DONE` or the close-out.
  A failure every task shares does not hold. The close-out block is unchanged and still comes at the same point.
  Units are never held.
- Task check freshness follows the bytes that were checked. `check_tasks` logs the blob id of each task file it
  reads. A failing check counts only while the task file still has those bytes, whatever its modification time. When
  the newest check is unclean (uncommitted changes, mixed servers, or a stale server), the newest clean check of the
  same tree is used. Logs from before this line was added use the old timestamp rule and fail open. Reading the checks
  has a 2-second budget. Past it, nothing holds or parks, and the close-out still comes. The close-out is recorded as
  given only once its text is complete.
- Filler dates in the seed are held after the shell too. A later unit whose commit changes the seed is held once per
  such commit while the seed's filler-date pool warning fires, and then lets go with a warning.
- The shared shell's top band is compared with its recording. `compare_sheet --pair` also writes
  `clone/private/compare/bands.json` (keyed on a digest of the app tree). The shell's stop reads it for the first
  screen. A red band holds the shell once with the fix to make, then turns into a `WARN band` line under UNVERIFIED in
  `STATUS.md`. The stop starts no browser.
- The lead's survey rule applies to the lead only. Build units read their own types' frames at full size.
- `walk_golden` never reports a mixed walk as a clean build. When the replays ran on another build than the golden
  walks, the top line is a WARN naming both. A line under it, `replays ran on: <build>`, names the replay build.
- Screen briefs fail closed on choice answers. The click right after a choice field always belongs to the choice and
  is left out. After that the brief lists no click until one names an answer (also left out) or a plain step line
  names it in click form ("click X", "press X", "open X", or the label alone). A step line that names a choice field,
  or that comes from the draft's choose line, never lists a click. A choice with no field click (radios) is dropped
  from its `choose` line, or from the task's start when there is none. Seams a step line names in click form are
  still listed; when in doubt a seam is left out instead.
- Golden replay misses on a name the page shows in another word order, case or punctuation say what the page shows,
  to copy character for character. `names.py --name TEXT` checks one name on the live page. Briefs show a recorded
  person in the form the screens draw them.
- The privacy scan no longer replaces a plan category shown as a label or fixed interface text when it is a programme
  word plus regulatory tier words only (for example "Medicare Advantage" or "Gold PPO"; "Silver Plan" has no programme
  word and is still replaced). Product names stay replaced. Everything else that 0.51.1 replaces is still replaced; a
  capitals citation in a note is kept only through one line in `clone/carry_over_allow.txt`, as before.
- Seed guidance: the rows on the first screen match the recorded screen's non-identifying columns (column set and
  order, formats, rows per page, status and type values), with invented identifying values.

Known issues:
- A recorded toolbar label that the brand rule takes for a product name is still replaced at commit. Keep it with one
  line in `clone/carry_over_allow.txt`.
- The workflow hold reads task checks only. A build that never runs `check_tasks` gets no hold from it.
- New app files that git does not yet track do not mark a task check stale.
- Step lines that fold several seams into one can leave a seam out of a brief, and a radio choice with no `choose`
  line can leave a screen's brief with no golden step.
- A brief can still name a chosen option when the live option label differs from the recorded one and a step line
  names that option in click form ("click Denied") with no provenance tying it to the draft's choose line, or when a
  `choose` line is written out of golden order.
- The shell unit's stop checks scan the working tree, not the committed files, and the shell's passed state lives in
  a file the build can write. Neither is the privacy boundary: every commit still runs the staged privacy scan in the
  pre-commit hook, and a release export is scanned again.
- Since 0.51.0 the golden walker spends about 40 ms more on every step (it waits two animation frames to confirm that
  scrolling and the pointer are still), so a 40-step walk takes about 1.5 times as long as in 0.48.2 (median about 124
  against 83 ms per step on one workstation).
- `commit_units.sh` can refuse a valid commit when several units commit at once. Its hook check pipes the
  `git_hooks.py check` output into `grep -q` under `pipefail`; when grep exits on the GREEN line before printf
  finishes writing, printf fails with a broken pipe and the check reads as not GREEN (seen once in CI, 1 of 4 parallel
  units, `tests/test_commit_units.py`). It fails closed: the unit is told to reinstall the hooks, a retry passes
  unless the race repeats, and nothing is committed unchecked. Present since 0.48.2; the fix is to feed the output to
  grep without a pipe.

## 0.51.1

Internal development build (not published). Fixes from a test build of 0.51.0. Changes since 0.51.0:

- The lead waits for the shell. In a solo build, before the `build-shell` unit commits, the lead's writes to app files
  (server code, seed, `data/`, `actions/`, static files, `app/`) are refused, through the edit tools and through shell
  writes. The hold opens once `build-shell` passes its stop check, once screen units have committed, or after two
  failed shell units, when the lead writes the shell itself; it never holds past the finish clock and opens for good
  after 20 refusals. Units are never held. The lead is told to read the timeline and type sheets and the trace notes,
  and to leave the full-size frames to the units (build-shell opens one per type); a frame a unit reads counts toward
  the survey.
- In a headless solo build, the lead's foreground run of a long plugin script (the privacy scan, task checks, golden
  walker, control sweep, environment and UI-text checks, gates) with a timeout over two minutes is refused with "Run it
  with run_in_background and wait for the notification". A Bash call with no timeout is judged by the session default,
  whatever comes before the script. Quick modes pass: `--help`, `-h`, `--version`, and a single-`--task` run of the task
  checks or the golden walker (also with its output redirected or piped). Every script passes after the finish clock.
  Units are never held.
- In an unattended build, a wakeup or cron call after `State: DONE` is refused. Builds with a person present are
  never held.
- The seed has one home: its records go in `data/seed.json`, which the template's `seeded_state()` in `server.py`
  reads on every reset (an inline sample stands in until the file exists). It stops with a message naming the file
  when it is not valid JSON or not a JSON object. A list or object under `app`, `seed` or `today` is refused; a plain
  value there is replaced, as before. Unit briefs point at `data/seed.json`. A shell with no `data/seed.json` is held,
  and the shell's stop scans cover the seed data and code that ship.
- Task checks replay on servers started from the working tree when the base server does not answer, serves another
  commit, or an explicit `--base-url` serves another commit; the log says why, naming the served commit and HEAD when
  they differ. A `--base-url` that does not answer is a WARN row. A slow server gets a second health check before it
  counts as down.
- The privacy scan of a directory skips a never-shipped file (inputs, recordings, `clone/private` and the like) only
  when git does not ship it, logs how many it skipped, and reads them with `--include-unshipped`; a file git tracks, or
  does not ignore, is read and is RED as never-ship. This holds next to a nested repository, through a symlink into
  `clone/private`, and for names whose accents are stored decomposed. A linked directory that ships and points outside
  the project, or into a never-shipped path, is RED. Outside git the scan goes by pattern and says so.
- Golden replay misses name a cause and a fix. `names.py` lists the names the episode runner finds on a live page and
  marks which of them the walker also resolves; a button or link whose `aria-label` hides its visible text is listed as
  not usable, with both names. A fill on a checkbox, radio or select, or a click on a native option, is a named RED
  that gives the step to write. A missed step whose text the page does not show names the page it is on and the app
  file that draws the name, or says no app file does. One miss gets one diagnosis. The
  verify-benchmark guide lists `names.py` and each of these causes with its fix.
- Screen briefs list the golden steps that act on their screens, from committed tasks and, at the first fan-out, from
  the golden drafts `draft_tasks.py` writes (a committed task with the same id wins; a draft field still to fill reads
  as a fill or choice on that field, never its value). Steps are placed by where the walk is: a label recorded only on
  one unit's screens goes to that unit; a label several units share goes to the unit the walk is on, and to each
  candidate when a click before it may have left the page. A click whose next step names a control not recorded on that
  unit's screens is marked as leading to another screen or state. Steps used by several tasks appear once, those that
  lead elsewhere first, up to 40 lines. No listed step names a value a task's evals compare or a personal-data term,
  and task ids in briefs are masked the same way; briefs live under `clone/private/` and never ship. Guidance: golden
  steps are drafted before the first fan-out from the recorded names, re-copied from the live page before a task is
  committed, every golden is replayed before commit, and each replay miss has one owner.
- A replay miss on a control scrolled out of view inside a scrolling panel gives a scroll step on that panel.
- The build guides name `data/seed.json` as the seed's home wherever they describe the shell.
- The lead's fidelity guide matches the survey rule: the lead reads the timeline and type sheets and the trace notes,
  and opens a type's full-size frames only when it writes that type itself; the build units read their types' frames.

Known issue (fixed in 0.51.2): the answer filter on screen briefs covers golden drafts only. Once a draft becomes a
task, a choice whose stored value differs from its visible option text (a code against a label) can name the option
in a later brief. 0.51.0 behaves the same way.

## 0.51.0

Internal development build (not published). Changes since 0.50.0:

- Golden walker replays what an agent's real input does. An action settles once every request it caused has
  finished, including a request a response handler starts later, capped at 4 s. Typing clears the field and then sends
  keys, so key filters and masks act as they would for an agent; a field that changes the typed text is a WARN. A
  select step names its option by the visible label only. A native date or time field given typed text is RED. A copy
  hidden only visually (opacity 0, off-canvas, clipped) counts as a twin, as does a non-field element carrying the
  field's name. A single enabled match among disabled twins resolves with a WARN. A field is also named by its title,
  then its placeholder. When no control matches but one reads the name plus a leading or trailing symbol, the miss says
  so. After a scroll step the walker waits at least 200 ms and until pointer input lands the same way twice (at most 5 s): a wheel
  past the page's edge pulls the content elastically while the scroll offset reads unchanged, and a click sent then
  lands on whatever sits above its target.
- A step judged to have no graded effect is exempt only when a replay without it would stop at the next step: the
  walker's own locate of the next step's target on the page before it decides (target usable: the step is judged;
  target missing or unusable, and that step comes right after: exempt). Page text that only prints the target's name is
  no target. When the locate cannot decide (a fault, an ambiguous match, a hidden copy), the page just after the step
  is compared with the page before it.
- Two golden walks that end differently: when one misses a field a golden step writes and so fails an eval the other
  passes, the check stays RED and a third walk counts how often the step fails to land, naming the step that writes
  what the lost eval reads. A field one walk leaves at its reset value counts as a dropped write whatever it is called
  when a lost eval reads it (alone or together with other dropped fields); a stamp no eval reads does not. A value both
  walks write differently is reported as a value that differs, not a step that did not land. Third walks run in
  parallel, and when walks one and three agree the message suggests one rerun. Walks that differ only in generated
  ids or timestamps keep the old message and blame no step.
- Task checks that cost no points no longer hold DONE: a value that matches the recorded one apart from case or
  spacing, and a task's length, are WARN rows with safe remedies (compare with a normalised value; never rewrite a
  task that replays). A saved counterexample replays its own steps and is judged on that end state; one that cannot
  replay is "not checked", never a verdict, and one that fails only on case or spacing is a WARN. A reply the app
  never reads that every task meets is one environment-wide row, also in single-task checks, and a repair run makes no
  task unit for it. Guidance: keep the template's save helper, and name in the goal every field an eval reads.
- Task check replays on servers started from the working tree whenever the base server serves another commit, and its
  log names the commit it replayed. Only app files count as uncommitted changes.
- Parking never moves a task for an environment-level row or for a RED that every task shares, never leaves a recorded
  workflow without a GREEN task, and gives a task with a blank workflow key its own group. The task hold names a fault
  several tasks share once ("fix it once") and lists a workflow with no GREEN task first. A reset compared across two
  builds (V11) no longer holds DONE.
- Stop hooks: the block count restarts on a main-thread Bash or Read call, as the CLI's own row does; while a repair
  or fix unit is running, the reserved close-out goes through only once the room has ended. A RED task log names
  `fanout.py --repair` for fresh, unowned items. A wait with no explicit timeout counts as a foreground wait when the
  default Bash timeout is over two minutes; health polls are exempt. The RED-task hold says the room's end is not
  something to wait for. After State: DONE the agent is told to cancel pending wakeups.
- Fan-out: the shared shell and seed are built by a first `build-shell` unit from the stage-1 instructions and seed
  rules, and its stop hold runs the seed and privacy checks. After two failed shell units the lead writes the shell.
  App-wide UI chrome that every recorded screen shows lives in the shell. A `fix-*` unit gets one hold to recheck its tasks on
  its own server. The shell unit's stop check fails closed. A shell unit whose stop is held reads as running until it lets go or an hour passes, so no second
  one is claimed. The `--repair` nudge and `fanout.py --repair` use one rule for which unit owns a task.
- Checks: a control whose aria-label differs from its visible text or label is RED (icon and symbol-only controls are
  exempt). The seed check warns when a birth or death date field holds more than 3 invented dates; filler rows reuse
  a pool of at most 2, each unlike every task record's date. The pair sheet compares the top band of each screen with
  its key frame and reports a fault shared by several screens once, as a shell fault.

## 0.50.0

Internal development build (not published). Changes since 0.49.1:

- Golden walker: a fill or select step finds its field by the field's accessible name (aria-labelledby when one of its
  ids names an element, else a non-empty aria-label, else the text of its labels), the name agents and evals resolve.
  A visible label that an aria name overrides no longer matches, so a golden that names the label fails in the build's
  own task check, at the step an evaluator would fail. Before, the walker accepted any of the three names. The miss
  names the overriding attribute and says to remove it or make it equal the label text.

## 0.49.1

Internal development build (not published). Changes since 0.49.0:

- Commit scrub keep list: every word of a personal-data line counts as a possible name, whatever its separators or
  order, except words that are never a name (organisation, unit, specialty, stop, legal and street-abbreviation words,
  titles, a credential in capitals after a full name and a comma, a lower-case connector, an id word before a number,
  a state code beside its ZIP, an interface-word field label such as "Ordering Provider:"). Such a word that is also a
  surname ("Street", "Group", "Po") is exempt only beside another one ("Health Plan", "PO Box"); a state code only on
  an address; a capital credential only after a full name and a comma ("Ann Lane, MD"). A name word never becomes
  keepable, even when it is also a month, compass, street, city or interface word; a label sharing such a word with a
  personal-data line is scrubbed rather than kept.
- The "fix first" escalation reaches only the unit that owns the hidden screens' entry type, and names the page and
  files where the entry goes.
- `compare_sheet` counts a `:param` page as redirected only when its path or hash route moved, not when a query
  string, a trailing slash or an in-page anchor differs.
- `compare_sheet` and `review_pairs` stop the clone server by its process group and always reap it, so a start
  command the shell does not exec into (a wrapper script, npm) no longer leaves a server holding its port.
- Commits bench-clone makes for the user (intake, quick_prepare, `stage --revert`) fill only the missing part of the
  git identity, never over a configured one; `stage --revert` says so when the commit still fails.
- CI: installs the word list the name checks read and runs the suite in parallel.

## 0.49.0

Internal development build (not published). Changes since 0.48.1:

- Fan-out builds: one builder group per about 45 recorded frames (2 to 6, never more than `concurrency`); `--groups`
  still overrides. Every unit brief starts with `bench-clone unit: <unit>`.
- New SubagentStop hook (`hooks/subagent_stop.py`): a build unit whose group still has screen types with no code is
  asked to build them before it stops, while the run has room. At most 3 holds per unit, never again after a stop with
  no new commit, and the unit's claim is released when it is let go. Coded but thin or unreached types are named,
  never held on.
- The DONE hold says what lifts it (the fix, or the room's end and when). A repeated refusal with the same open items
  gets a one-line reply; the full goal text prints at most every 15 minutes or when the scoreboard changes.
- Scoreboard: when nothing changed since its last full print, the stop and commit hooks print one line and its Next
  line. The first-pass line tells "no code" apart from "coded, not yet rendering or reached" with a reason per type.
- Builders return `partial` only when a type of theirs has no code; they decide recording-faithful defaults
  themselves and list them under `decided`, and seed fields they need under `seed`. `fanout --fix` adds a build item
  for each type with no code and a reach item for each coded type the reach walk does not reach, naming the recorded
  entry when one is known.
- `compare_sheet` shoots a route with a `:param` segment at a URL the reach walk saw, or at a record id from
  `/__bench/state`, accepting only a page that renders and does not redirect or show a not-found page.
- Commit scrub: prep sends a term the recordings show as interface text (a field label, tab, column, button or
  option) to review instead of mapping it; the keep list (`carry_over_allow.txt`) spares organisation, product and
  interface-label terms only, never a person's name (or a word of one), an id, a date, a phone, an email or an address.
- `quick_prepare` writes nothing when the project folder holds no recordings and prints the right command; it folds
  every leading commit made by intake.
- Walker and golden paths: re-rendered controls are found again; one control per label; split views and the active
  tab come from the page; sign-in pages never own a frame; the full-check lock waits on a live holder and takes over
  a dead one; `--privacy` waits only on units that hold app, action, data or server files.
- Python 3.11: nested f-strings no longer reuse their outer quote.

## 0.48.2 (2026-11-14)

Changes since 0.6.0, by area. Versions 0.7 to 0.48.1 were internal development builds and were never published.

Terms used below: a *solo build* is one unattended Claude Code session that builds the whole clone
(`"build_mode": "solo"` in `clone/config.json`); some holds and reminders apply only to it. The *playbook* is the
`## Playbook` section of `clone-from-videos/SKILL.md`, the rules a build keeps in view. A *fresh* build or recording
set is one the plugin was not tuned on.

### Breaking changes

What a 0.6.0 user will notice. Every hook does nothing outside a clone project (no `clone/config.json` at or above
the working folder) except `agent_guard.py`, which refuses a bench-clone builder spawn or a Workflow that names
bench-clone when no clone is at or above the working or start folder, so such agents never work in the wrong folder
(0.6.0 did the same).

- Plugin description (`plugin.json`, `marketplace.json`): now for healthcare web apps (EHR, payer portal, fax or
  coding tool) and de-identified clones.
- `builder` agent: no `isolation: worktree` and no branch. Builders work in the project's one shared checkout, never
  run `git add`, `git commit`, `reset`, `checkout` or `stash`, and commit only their own files with the
  `commit_units.sh` command in their prompt. A builder returns the schema JSON its prompt gives, with details in
  `clone/notes/reports/<unit>.md`, instead of the `UNIT / BRANCH / SHA` report block. The fixed `screen`, `shell`,
  `trace` and `golden` unit specs are gone: the prompt names the unit. `maxTurns` is 120 (was 60).
- `merge_job.sh` is removed: there are no builder branches to merge. `commit_units.sh` replaces it.
- `verifier` agent: the `trace-check` mode is removed. It commits through `commit_units.sh`, never `git add` or
  `git commit`.
- `guard.py`: from a helper agent (a subagent), git is default-deny: only `status`, `diff`, `log`, `show`,
  `rev-parse`, `ls-files`, `grep` and `blame` pass. It now also runs before Monitor, ScheduleWakeup and CronCreate.
- `agent_guard.py`: now also runs before a Workflow. It refuses a builder spawn or a Workflow when the clone's
  personal-data git hooks are not installed (`git_hooks.py check` not GREEN; fix with `git_hooks.py install`), and a
  builder spawn or bench-clone Workflow with no clone at or above the working or start folder. It no longer
  requires starting Claude Code inside the clone. In a solo build, foreground builder spawns are refused (in at
  most two or three messages per build, then let through).
- New hooks inside a clone project: `read_guard.py` refuses Read, Grep or `cat` of the plugin's own script source;
  `look_guard.py` holds the first app write until the recordings' timeline and type sheets are read; `opening.py`
  (through `guard.py`) holds the opening order; `post_tool.py` (PostToolUse, PostToolUseFailure) and
  `pre_compact.py` (PreCompact) add context and never refuse.
- `defaults.example.md`: `Judge model` is now `Rubric model`, and `Agent cap` (3 agents) is now
  `Workflow concurrency` (8 units, the build and check workflows' `cap` argument). Rename both keys in an existing
  defaults file. `intake.py` writes it to `concurrency` in `clone/config.json` (`--concurrency`; `--agent-cap` still
  works), the key `next.py --workflow-args` reads; an existing config's `agent_cap` is no longer read.
- `carry_over.py` can turn an existing clone from GREEN to RED at the release gate:
  - A recorded toll-free number, and a recorded address shown for 3 or more patients (a facility's or shared address),
    that ships is now RED. In 0.6.0 both were WARN.
  - Recordings declared synthetic (`personal_data_file: "none"`) no longer make copies a WARN: every recorded value
    that ships is RED, and `"none"` while `real_people` is true is RED.
  - With no recording frames to compare it is RED (0.6.0 stopped with an error, or passed when the recordings were
    declared synthetic).
  - An allow-list entry that holds a phone or fax number, a date, an email, a street address, a person's name or a
    labelled ID is RED whatever its reason (0.6.0 suggested allow-listing a payer's published fax line). The allow-list
    file and `clone/evidence/` are now scanned like any shipped file.
- `check_tasks.py`: rewritten as the task-set checks (V1 to V19 below); `--headed` is removed. `--task` and
  `--base-url` are unchanged.
- App template (new clones only; an existing clone keeps its copy): `server.py` drops state keys that start with `_`
  from `/api/state` and `/api/act` replies (evaluator-only facts), and serves the full state only to requests with
  the `X-Bench` header.

### Hooks

- `session_context.py` (SessionStart: startup, resume, clear, compact): inside a clone it re-shows, in at most 40
  lines, the build's work list, the playbook, the current phase's guide and the current stage.
- `worklist.py`: one list of what a solo build still has to do (recordings looked at, screen types built, workflows
  with tasks, checks green). The session card, the Stop reminder, PreCompact and `stage.py` all show the same list.
- `guides.py`: delivers the guide a step needs as context at the moment it applies; it never refuses anything.
- `opening.py`: holds the opening order with refusals: survey every recording, then write every screen type, then
  check. A hold is bounded and says how to clear it.
- `look_guard.py` (PreToolUse on Write, Edit, MultiEdit and Bash): the first app write waits until the recordings'
  timeline and type sheets have been read; reads are logged in `clone/.hooks/looked.json`.
- `post_tool.py` (PostToolUse and PostToolUseFailure): logs what the build has looked at, shows the scoreboard after
  an app commit and brings the tasks guide in early; it never refuses.
- `holds.py` and `build_hold.py`: Stop-time support for a solo build. Each stop gets information on what is left;
  the privacy holds stay hard. A task whose golden path does not replay is moved out of the shipped set when the
  build ends, never leaving the set empty.
- `stop_nudge.py` (Stop): names a `State: DONE` line that goes on after DONE, and a shipped file that still holds a
  drafted vendor or product name.
- `pre_compact.py` (PreCompact): tells the compaction what the build must still know afterwards (files written,
  checks run, the work list).
- `read_guard.py` (PreToolUse on Read, Grep, Bash): the plugin's own scripts are run, not read; each prints its own
  usage.
- `agent_guard.py` (PreToolUse on Agent, Task and Workflow): a builder or workflow starts only with a clone to work
  in and the personal-data git hooks installed there.
- `guard.py`: the 0.6.0 blocks (pattern kills, deletion, `git add -A`, attribution, foreground waits) now also cover
  Monitor, ScheduleWakeup and CronCreate waits; helper agents get read-only git, also through `sh -c`, `env`, `eval`
  or `xargs` (see Breaking changes).
- `hooks.json`: registers every hook above; `session_context.py` sends its card in up to five parts so each stays
  under Claude Code's per-hook output limit.

### clone-from-videos

- `quick_prepare.py`: everything before the build in one command with no model turns: intake from the request text
  (`prompt_intake.py`), `intake.py`, scaffold, prep, brief and ceilings.
- `prompt_intake.py`: intake answers taken from the user's request text alone, so a build can start without asking.
- `intake.py`: one idempotent command for the mechanical half of intake (mode, base URL, viewport, zoom, clock,
  budget, workflow concurrency (`concurrency`, how many units the build and check workflows run at once), persona).
- `scaffold.py`: lays down the app template, the `/__bench` contract and the replay tools before any screen exists;
  a file that already exists is never overwritten.
- `brief.py`: a short index plus one brief per recorded screen type, opened when that type is built.
- `fanout.py`: splits the recorded screen types into briefs for parallel background builders; `--fix` writes fix
  briefs from the critics' diff lists.
- `stage.py`, `next.py` and `status.py`: the solo build's stages, where the build stands (from files, git and check
  logs only), and the `## Status` / `## Running` sections of `clone/NOW.md` regenerated from those facts.
- `scoreboard.py`: one read-only table of where the clone stands per screen, task and check, from outputs already on
  disk; it starts no server and writes nothing.
- `quick_check.py`: the build's own check in one command (server, reset, reach, look, text, tasks); `--fast` is a quicker
  subset. `gates.py` runs only the three hard gates on HEAD.
- `reach.py` and `built.py`: which screens in `clone/trace/screens.md` a user can reach by clicking from the start
  page, and which recorded screen types count as built from what the clone renders.
- `state_check.py`: recorded states of a listed screen (a tab, a dialog) the clone cannot show.
- `seed_check.py`: the first rows of every list are complete records, so a tab a recording shows filled is not
  empty in the clone.
- `compare_sheet.py`, `review_pairs.py`, `style_diff.py`, `frame_spec.py` and `layout_gate.py`: model-free look
  checks: side-by-side sheets, full-size review pairs, per-label style differences, per-region pixel and colour
  differences, and the shell gate.
- `ceilings.py`: how alike each recording is to itself, written once at prep; it sets each screen's look and text
  targets.
- `text_coverage.py`: recorded interface text the clone's code lacks.
- `draft_tasks.py`: one task skeleton per workflow recording, written while the screens build.
- `scrub.py` and `privacy_fix.py`: replace recorded values left in the clone's files with consistent surrogates, in
  place, then scan.
- `validate.py`: runs the request's own task checker on every task at once, one per free port, one line per task as it
  finishes.
- `same_run.py`: a check run again on unchanged files prints its last result instead of running again.
- `session_metrics.py`: a one-line efficiency readout of a session transcript.
- New references: stage guides `stage-1.md` to `stage-5.md`, `screen-loop.md`, `workflow-path.md`,
  `fidelity_review.md`, `formats.md` and `check-in.md`; a `critic` agent for the per-screen fidelity review.
- Workflows `build.js` and `check.js`: the build as inventory, catalog, screens, tasks and ledger units in one shared
  checkout, then a privacy gate, full check and blind audit followed by fix units and a re-check.
- `SKILL.md` is rebuilt around the playbook and the stage guides; `references/intake.md`, `efficiency.md`,
  `epic-lessons.md` and `final-report.md` follow the shared-checkout build.

### build-environment

- `surrogates.py`: replaces organisation names as well as people (common words kept outside the organisation's
  phrase), keeps interface labels that happen to hold a word of a recorded name, recognises NPIs by their check digit, and
  adds `check-origin` (RED on a seed, state or data value the recordings show). It WARNs when `clone/private/` is not
  git-ignored.
- `references/tasks.md`: golden-step rules the new checks enforce (one element under every reading, how gestures
  are counted, a created task is its whole recorded workflow).
- `references/healthcare.md`: what never ships (`clone/NOW.md`, `clone/notes/reports/`, `inputs/` and the
  personal-data file join the list), organisation names get surrogates unless the user says it is public, and the
  word "HIPAA-compliant" is never written.
- App template: `app.js` records every page view as `state.signals.viewed['<path>']` (a gradable read), reads every
  reply so no request stays open, and lets one file hold several screens; small `app.css`, `index.html` and
  `screens/home.js` fixes.

### verify-benchmark

- `check_tasks.py` and `walk_golden.py`: each task's golden path replays with real input; the reference solution
  passes, the reset state and a navigate-only replay fail, every target is unambiguous, every typed or selected value
  has a visible source, and wrong end states fail. Each check prints its id (V1 to V19, listed in the header of `check_tasks.py`) and class.
- Task length window: a golden path has 20 to 80 counted actions (scroll, hover and wait are not counted).
- `a11_provenance.py`: a golden step whose value or effect no deterministic eval grades is RED.
- `told_values.py`: every value an eval compares and the agent must enter is told to the agent first.
- `task_rules.py`: task-writing rules (goal contradictions, scripted detours, evals on unasked fields, workflow
  coverage, answer keys backed by the records).
- `dead_controls.py`: recorded controls on golden-path screens that do nothing are RED.
- `agent_view.py`: what an agent can find on the page, used by the reach and task checks.
- `port_lease.py`: a port lease shared across processes, so two checks never start servers on the same port; lease
  files live inside `.git`.
- `brand_scan.py` and `privacy_gate.sh`: no real company, plan or product name ships; one personal-data gate
  (deid_scan, carry_over, brand_scan, surrogate origin, secrets) to run before a push, deploy or release.
- `commit_units.sh`, `unit_claims.py` and `trees_dir.sh`: builders commit only their own files in one shared checkout
  (no worktrees); claims lapse when a unit stops; git-archive trees live in a private cache directory.
- `validation_report.py`: VALIDATION.md rows read the newest log per check and the build it tested.
- App template: `tools/contract.py` (reset, state and eval from the command line), boolean page-view records, and a
  client that reads every reply.
- `deid_scan.py`: also finds Anthropic API keys (`sk-ant-...`) in every text it scans, naming the place but never the
  value; an image byte-identical to an extracted frame is RED; a never-ship path that is staged is RED. Fewer false
  REDs: an ordinary word fuzzy-matches a listed name only through vowel swaps, lines the plugin itself ships are not
  matched, a one-word name inside a longer word is not a hit, and markup tags split words.
- `git_hooks.py`: the pre-commit hook now also runs `scrub.py` and `carry_over.py`, refuses a partly staged file,
  fails closed on anything but GREEN, and finds the terms file from a linked worktree.
- `sweep_controls.py`: a disabled control needs a cited frame (`clone/disabled.json`) and an empty panel a cited
  frame (`clone/empty.json`), else RED (`UNCITED`, `EMPTY`); a message the
  recording itself shows counts as the control's answer.
- `check_ui_text.py`: recorded values of selects, filters, tab lists and menus that the clone does not offer are
  WARN, and RED on a task's start screen.
- `fidelity.py`: a pair far below the recorded screen's words (recall under 0.3) is a missing or wrong screen, never
  "a different state"; zero pairs is not a pass.
- `carry_over.py`: also finds organisation names a recording shows (a capitalised phrase ending in an organisation
  word, a seed payer, plan, facility or vendor field, a full payer or vendor name in seed rows) and recorded product,
  vendor or payer names left in a shipped note (STATUS.md, REPORT.md, README.md); person names next to a person word
  or credential (Dr, nurse, signed by, MD); and more labelled IDs (authorization, referral, license, serial, lot,
  device ID, UDI). Fewer false REDs: 555-0100 to 555-0199 numbers, zero-padded counters under 1000, runs like
  1234567 and department names stored under a person key are exempt. `--brands-report-only` (the pre-commit hook)
  reports organisation hits without failing; the full privacy gate still holds on them.
- `bench_common.py`: `real_people` is read as intake set it in the first commit (a later change is RED); which tasks
  are ported is inferred from the inputs; evals gain `norm()` for typed text in any case or spacing.
- `run_episode.py`: a lost network pauses the episode instead of ending it; OpenRouter's "Provider returned error"
  400 is retried; the reference replay scrolls to a control below the fold and drives native selects by keyboard.
- `ci_watch.sh`: idles until a task has evals and a golden path, spaces full runs (`--min-gap`), and starts one only
  under `--max-mem-pct` and above `--min-cpu-idle`; a docs-only commit inherits the last result once the privacy
  scans pass on it.
- `verify_sharded.sh` and `release_chain.sh`: tree copies live outside the project (`trees_dir.sh`), so an old
  commit's data never sits in the clone.
- `SKILL.md` and `references/checks.md` list the new checks; `fidpack.py` wording.

### trace-recordings

- `prep.py` and `prep.sh`: recordings to de-duplicated, OCR'd frames grouped into candidate screens, a personal-data
  draft and one packet per screen; scripted, no model calls, run at background priority.
- `extract_frames.py`: key frames, contact sheets and a draft trace to annotate.
- `SKILL.md`: trace builders work in the shared checkout and commit with `commit_units.sh`; `trace-format.md`
  wording.

### Other agents

- `phi-reviewer`: `clone/NOW.md` is git-ignored and never ships; a tracked or once-committed NOW.md is itself a
  finding.

### Tests

- Fire tests for every hold and guard: each is breached on purpose and seen firing, and quiet on the fixed case.
- Synthetic zoo clones exercise the checks end to end; nothing from a recording is used or printed.
- A content-free event trace of recorded build streams replays through the hooks (`tests/extract_build_trace.py`,
  `tests/fixtures/build_replay/`).
- Doc/code consistency: every script and flag the skill docs name exists, and every hook output fits the size limit.

### Fixes after the first 0.48.2 commit

- A clone server started by `compare_sheet.py` or `review_pairs.py` is stopped by its process group: SIGTERM, a
  wait, then SIGKILL, and the shell is reaped, so a server that ignores SIGTERM no longer keeps its port.
- `stage --revert` commits with a fallback identity when the machine has no git identity set.
- Python 3.11: nested f-string quotes in `agent_view.py` and `walk_golden.py` are rewritten so both files import on
  3.11.
- CI installs `wamerican` (the name checks read `/usr/share/dict/words`) and runs the tests on all cores.

### On main after 0.6.0, first released here

- `rank_check.py` (new, verify-benchmark step 4): with the original or a test instance of it, checks that the clone
  orders agents the way the original does. Model-free statistics on per-task scores (CSV, or run_episode trajectories):
  per-model gaps with a paired task bootstrap, the average shift, Kendall tau and Spearman with tau's bootstrap CI, a
  ceiling from two repeated runs of the same models (rep-1 vs rep-2), and which model pairs the original separates the clone keeps or reverses (RED on a reversal).
  On stored replays of nine models on two fax-portal builds that pass every internal check, it keeps 7 of 10 pairs on
  one and WARNs that the other separates none.
- `carry_over.py`: recordings declared synthetic (`personal_data_file: "none"`) no longer switch the check off.
  The same comparison runs; each recorded value that ships is a `WARN declared synthetic` line and the result counts
  them, so one wrong intake answer can no longer hide copied patient data. Three earlier fax builds declared
  synthetic shipped 143 to 146 of the original portal's 146 seed identifiers with nothing reported. This release
  goes further and makes those copies RED (see Breaking changes).
- `validation_report.py`: VALIDATION.md now also shows fidelity (required once `clone/frames/` exists; advisory, so
  GREEN or WARN on HEAD passes, and the row shows its recall and SSIM medians and coverage) and `milestones_check`
  (required once a task has `"milestones"`; GREEN on HEAD only). The end-of-build page now covers benchmark checks,
  personal data and fidelity in one place.
- `milestones.py check` logs the commit it checked (`build: <sha> (the tree)`), so its log can count for HEAD.
- `walk_golden.py` warns when no eval reads an entry the reference solution typed and the task already names (goal or
  empty state: a supplier, a number, a code). The altered-solution checks alter only what the evals read, so a fax
  rule that checks the number but not the recipient passed them; on three earlier fax builds this flags the unread
  recipient name on 10 and 11 of 15 tasks of two builds and nothing on the third. A lookup is not an answer: text
  that names a record the empty state already has (a case number typed into a search box) is skipped when it lands
  only in an activity log no rule reads or in screen state, and in no list item the walk added or changed (a fresh
  lab build had 28 such false WARNs out of 36 tasks, now 0; the fax recipient flags are unchanged).
- `walk_golden.py`: a key step (End, PageDown) waits for the scroll it starts. Chromium animates a keyboard scroll,
  and under background CPU priority it began ~230 ms after the key, after `settle` had returned, so the next control
  was measured where it had been: two fresh builds were RED on every task ("covered by <nothing>") while their own
  build logs were GREEN. Under that priority Chromium also dropped an End pressed soon after a load or a
  client-side route change. `settle` now also watches scroll offsets, and a key step waits 1 s before the key (an
  agent presses one seconds after the screen changed) and at least 500 ms after it.

## 0.6.0 (2026-11-05)

Healthcare-first release: recordings may show real patients, nothing that ships may; a recordings-anchored fidelity
score; task milestones.

Personal data (enforced by scripts):
- `deid_scan.py` covers everything that ships: file names, image and PDF text (local OCR; RED if no OCR engine), the
  whole git history (blobs, commit and tag messages, every past path), `--export DIR`. Terms also match one or two OCR
  slips per word and their digit-only form. Git-ignored files are not scanned (they do not ship); RED if frames,
  `clone/raw/`, videos, OCR caches, the alias map or the terms file are tracked, in history, or not ignored. Matched
  text is never printed, including inside file names.
- New `carry_over.py`: identifiers a recording frame shows (IDs, full dates, phones, emails, SSNs, addresses, names next
  to a label or in seed name fields) found anywhere that ships, whether or not anyone listed them; WARN on phones,
  emails and SSNs outside reserved fictional formats; public values allowed only with a reason.
- New `git_hooks.py install|check`: pre-commit and commit-msg hooks run deid_scan inside git; fail closed.
- New `build-environment/scripts/surrogates.py map|check`: consistent surrogates in reserved formats, one date shift
  per patient, Safe Harbor age and ZIP rules; the real-to-surrogate map stays in `clone/raw/`.
- `release_chain.sh` scans the exported tree before sync and deploy; `verify_sharded.sh` adds the history scan and
  carry_over; `validation_report.py` requires carry_over when frames exist.
- New agent `phi-reviewer` and reference `build-environment/references/healthcare.md` (coverage question at intake,
  replacement data, documents, code-set licensing, trap tasks, release order).
- What counts as a match, widened over three rounds of blind red-team sets:
  - names: initials, nicknames (about 160 groups), either order, middle names, fields split across lines, columns or a
    JSON object, and X12, HL7 and `LAST/FIRST` separators;
  - dates: every common format, plus YYYYMMDD, HL7 timestamps, DDMONYY, spaced form dates and `date(y, m, d)` literals
    (never a year alone, never a date inside a version string);
  - IDs of any shape next to a recorded label (MRN, accession, member/subscriber, claim, encounter, NPI and more); a
    group number does not count, since it is shared by all members;
  - emails: encoded or obfuscated; addresses in segment and fixed-width formats;
  - text is matched after joining JS string concatenation and SVG text runs, splitting camelCase/snake_case
    identifiers, and decoding base64.
- Office files (.docx/.xlsx/.pptx/.odt and similar) and gzip files are read. Any other shipped binary that no extractor
  reads is a WARN, never a silent skip. Images are OCR'd at 1x and at 2x with autocontrast.
- carry_over: a toll-free number, or an address seen on 3 or more patients' screens, counts as a business line or
  address: WARN, not RED.
- A full scan that cannot see the project is RED: a project nested in another repository without its own `.git` used
  to scan 0 files and print GREEN.
- Measured on planted identifiers, scored once each on frozen detectors. Both held-out sets were built by a red-team
  agent that never saw the detectors:
  - lab system (312 plants): listed 83%, unlisted 55%;
  - medical-coding system (296 plants, 26 channels): listed 95%, unlisted 60%;
  - false REDs on decoys: 2/12 and 1/16.

  Every miss class from both sets is now fixed and kept as a regression test.
- phi-reviewer: 120 turns, batched searches, findings written to a `.tsv` as it goes, and a default deliverable
  `clone/evidence/phi-review-<sha12>.txt`. On the lab set it found every plant the scripts missed (an upper bound;
  those plants were easy to spot).

Fidelity:
- New `fidelity.py`: pairs each recording-anchored golden step and each `screens.md` screen with its recorded frame
  (best of the screen's frames; different-state pairs reported apart), scores UI-text recall and precision, layout
  offset and SSIM (same definitions as the paper's original-anchored scorecard), and coverage; writes side-by-side
  pairs and a worst-first REVIEW.md. WARN only. REPORT.md gains *Fidelity* and *Personal data* sections, which
  `done_check.py` requires.
- Three defect signals were added after a defect-injection test. Before them, the WARN line caught 10 of 36 injected
  defects and none of the 20 label defects:
  - **label:** recorded interface words (words in the trace or screens.md, so OCR junk is excluded) that are missing
    from the clone. Every one is listed in REVIEW.md; the WARN names only words missing since the previous
    fidelity.json, so a good build's stable misses do not flood the log;
  - **displaced lines:** matched lines more than 48 px off the pair's common offset;
  - **worst tile:** SSIM on a 4x4 grid against the best-aligned frame.

  The layout thresholds were calibrated on unmodified reruns. On a held-out sample of 25 live-validated mutants, a new
  WARN named 22 of them (labels 13/15, panel moves 7/8, missing controls 2/2), with 3 false alarms in 50 rerun pairs,
  all from one flaky pair.
- Without Apple Vision (Linux, CI), tesseract reads every image at 2x in two passes: a greyscale, autocontrasted copy,
  then the ink that stands out from its local background (white labels on coloured buttons and banners), the second
  pass kept only where the first read nothing. At a screenshot's own size tesseract dropped whole tinted panels and
  any text inside a filled box, so fidelity, check_ui_text, carry_over's recording side, the disabled-control check
  and deid_scan's image text missed it. Delete `clone/frames/*/ocr.json` made by tesseract before 0.6.0 to re-read the
  frames.

Milestones:
- New `milestones.py check|report`: 2-20 model-free milestones per task marked on golden steps (one step may end
  several), checked by walk_golden (each holds at its mark, outcomes hold to the end, none on the start page);
  `run_episode.py` records milestone vectors and per-step timing; `report` summarises where episodes stopped.

## 0.5.2 (2026-11-05)

Two more false RED classes from a held-out medical-coding build, each with a test that fails without the fix;
on the five builds the sweep was designed on, all 1,767 labelled rows are unchanged.
- A row marked selected by a suffixed class (`cb-row-on`) is recognised as selected, and clicking it, or a link inside
  it, reads SELF even when the click changes the DOM invisibly (the row only dropped a second highlight class): was
  SILENT. "Selected" is read at the click, on the control and the row it sits in.
- A field that draws its own border has no dead zone in a filled wrapper's padding either (a textarea in a white
  dialog body): was DEAD. A separate filled piece beside it, such as a search-icon cap, still counts.

## 0.5.1 (2026-11-05)

Sweep fixes from its first run on two builds it was not designed on (a medical-coding build and a lab build):
there, 24 controls read RED and none was a defect. Each fix has a test that fails without it.
- Each check opens its page in a new browser context, so a preference an earlier check saved in localStorage (which
  the server reset does not clear) no longer hides the control under test ("control not found after setup").
- A checkbox or radio inside a `<label>` is measured with its label for SMALL: the label's text toggles it too.
- A link wrapped onto two lines is clicked at the centre of its larger piece, not between the two (false COVERED).
- An input that draws its own border has no dead zone in the padding of a wrapper ruled off by a border (false DEAD).
- "No change" from Refresh, Reload, Restore, Revert, Select All, Clear or a search button is a WARN, not a RED: with
  nothing to do, a working one changes nothing either.
- A click that changes nothing and pushes the URL already shown (`history.pushState`; a button that opens the screen
  that is open) is SELF, as a link to the current page is.

## 0.5.0 (2026-11-05)

New checks that need no model, aimed at the defect kinds the 0.4 checks missed (an audit of three fax-portal builds
found 92 defects, of which the old checks flagged 3). All stay WARN unless noted; each has a test that fails with the
check removed.

- **check_tasks.py** (new): no task's evals credit another task's final state (RED; the state must also fail on that
  task's own start), and every value a goal makes the agent type is shown on a screen the golden path reaches, or is
  the goal's own template filled from one (WARN).
- **check_ui_text.py** (new): every interface string appears in some recording frame (OCR; data masked), or is listed in
  `clone/UNRECORDED.md` (WARN).
- **sweep_controls.py**:
  - a disabled control needs evidence in `clone/disabled.json`, and the cited frame must show it faint
    (`frame_evidence.py`, new); a control marked disabled but painted like its enabled neighbours is WARN;
  - a clickable without an ARIA role or accessible name is WARN;
  - every task's start state and the states inside its golden path that show new controls ("waypoints") are swept;
    entity pages of the same screen count once;
  - dialogs opened from tabs and menus are reached;
  - false labels fixed (found by running on five real builds, each with a test):
    - Playwright's caret-hiding screenshot leaves `style=""` on inputs, which read as a DOM change;
    - toasts from earlier steps now finish before each check, and pollers are not waited for;
    - a no-op click on the item already marked selected among its peers is SELF;
    - a modal left open by an earlier golden step is the overlay (the page under its shade was swept);
    - a closed off-screen drawer is not taken for a modal;
    - a last step that loads a new page no longer crashes the overlay lookup.
- **walk_golden / run_episode settle:** a request leaves the open set at its response when its body came whole with it,
  else at requestfinished. Chromium never finishes a fetch whose body the page leaves unread, which held every step to
  the 4-5 s cap; a streamed body is still waited for.
- **walk_golden:** hover/drag golden steps are allowed only when `clone/config.json` `agent_actions` gives them to the
  agent.
- **validation_report.py** (new): writes `clone/VALIDATION.md`, one row per check with its newest result, the build it
  tested and what the check cannot see; `verify_sharded.sh` also runs `check_tasks.py`.
- **bench_common:** a log names the build it tested, and WARNs when the server reports no or a stale build sha; the
  app template's server reads git for it.
- **Tests:** 135 (+1 skipped without a private transcript), fixture app extended.

## 0.4.1 (2026-10-16)

Packaging only; no change to skills, agents, hooks or script code.

- The four shell scripts (`ci_watch.sh`, `merge_job.sh`, `release_chain.sh`, `verify_sharded.sh`) are executable, so the skills can run them by path as their docs name them.
- CI runs `claude plugin validate --strict` on the marketplace and the plugin.
- README points the runtime install at the pinned `requirements-dev.txt`.

## 0.4.0 (2026-10-15)

First release in this repository. Fixes found while building a lab-system clone with the plugin loaded (2026-10-05 to 10-07).

- **CSS zoom:** the checks read the browser's own rect scale instead of assuming `rect × zoom`, so they are correct on Chromium before and after 128 (which changed how zoomed rects are reported). Tested on both builds.
- **walk_golden:** any eval that passes on an empty state `{}` fails the check.
- **sweep_controls:** a fresh browser per task start (one browser over ~1,500 pages crashed screenshot capture); DEAD label for dead zones inside a text field's visible box; a start state that crashes becomes an ERROR row and the sweep still prints its RESULT; waits up to 5 s for an opener on a loaded machine.
- **verify_sharded:** task-start sweeps split into one chunk per sweep port and run first.
- **deid_scan:** an exact copy of the terms file under `clone/evidence/` is the list, not a leak, in the default scan only; a copy anywhere else still fails.
- **bench_common:** `SSL_CERT_FILE` defaults to certifi when unset, so HTTPS checks work on python.org Python builds.
- **run_episode:**
  - network outages wait up to 10 min before ending an episode;
  - OpenRouter's 400 "Provider returned error" is retried like a 5xx;
  - a response body gets 5× the step timeout in total before it is retried;
  - a reply cut off at `max_tokens` is recorded as a `truncated_output` event;
  - `--reasoning-effort low|medium|high` is sent as OpenRouter's `reasoning.effort` and recorded in the trajectory.
- **Repository:** tests carry their own fixture app (`tests/fixtures/`), CI on Linux, README, citation and licence files.

## 0.3.0 (2026-10-04)

Efficiency and accuracy changes from a retrospective of a 38-hour clone build run without the plugin loaded (main thread idle 56% of the time, about 29 serial full checks).

- An *Always* card re-injected at session start, resume, clear and after compaction; a one-time Stop nudge while `clone/NOW.md` lists open items; an hourly self check-in.
- The guard hook blocks foreground waits; `agent_guard.py` blocks builder spawns outside the clone's repo.
- Background per-commit CI (`ci_watch.sh`) with an ERROR state, task-start sweeps in sharded verify, a CI gate in `run_episode.py`.
- `walk_golden.py` scores wrong answers (a superset of the answer is a WARN only).
- `release_chain.sh`, `merge_job.sh`, `done_check.py`, `session_metrics.py`.

## 0.2.0 (2026-10-01 to 10-02)

Compacted from the first prototype into a standard plugin: 4 skills, 3 agents, a Bash guard hook and standalone check scripts. Builders run in their own git worktrees with one server port each. Speed tooling added: `verify_sharded.sh`, `ci_watch.sh`, `fidpack.py`, `fidbisect.py`. Episode runner hardening: wait for in-flight requests before each observation, retry transport failures, refuse a stateless demo server.

## 0.1.0 (2026-09-30)

Internal prototype (a CLI with a defect zoo and behaviour evals), written from the lessons of hand-run clones of an electronic health record system. Not released.
