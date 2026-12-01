# Provenance of bench-clone's checks (0.51.3 onward)

bench-clone was developed by building clones of real web apps and scoring each build with a separate, frozen
evaluation suite (visual and text fidelity, reach, workflow replay, a task-set judge, a task validator (not the plugin's `validator`
agent) and leak scans).
One app (a prior-authorization portal from HealthAdminBench) was the development app from v0.38 on, and about twenty
versions were tuned there against that suite's results. This file lists what that loop put into the plugin, what
0.51.3 removed, and what it keeps, so results on the development app are read as in-sample.

## Removed in 0.51.3 (copied from, tested to agree with, or fitted to the evaluation suite)
- The "opposite decision" wrong run (0.47.5-0.51.2): its outcome words, quoted-phrase pattern and branches were made
  equal to the evaluation suite's task validator and differential-tested against it.
- The "values told" check (0.48-0.51.2): same name, signature and exceptions as a validator gate.
- The "value provenance" check (0.48-0.51.2): validator helper names and rules, and a message telling the model that a
  stricter external test exists.
- The task parking classes (0.48-0.51.2): the list of checks that parked a task mirrored the validator's invalid gates.
  Now a task is parked only when it cannot be done or cannot tell doing from not doing (schema or step budget, the
  reference solution fails, every eval already holds on the reset state, a nondeterministic replay, an inexact reset).
- Reach rules fitted to the suite's crawler (0.43-0.51.2): a screen reached only through a list's 4th or later row
  counted as unreached, and a sign-in that needed typing was RED, with the remedy to make it open on a click with empty
  fields. The crawler only clicks and opens the first rows; agents do neither limit. Removed, with their hold and texts.
- Differential tests that ran the plugin's checks against a copy of the validator, behind an environment variable.
- Every model-facing mention of the validator's file name, and the phrase "real test".

## Kept, and chosen or calibrated on the development app's scored results
These are general rules implemented from the recordings and public practice, but the choice to add them, or their
thresholds, came from scored losses on development apps:
- Look target 0.45 and floor 0.6 x the recording's own ceiling (fitted for agreement with the visual judge); colour
  and size tolerances in the screen diff and the shell layout minimum (calibrated on scored screen pairs).
- One single-screen look in the fast check; screen-list completeness before tasks; inert recorded controls; recorded
  fold and as-loaded entry checks (the brief states a 1280x720 viewport).
- A workflow field per task, two tasks per workflow, no twin outcomes, no padding, the 20-80 action length WARN (from
  the development task-accuracy plan, not the build request), unread fetch replies, unique locators, the workflow hold, top band and one
  chrome owner, the exact-name hint, and walker fixes made where it disagreed with the validator on scored tasks (select
  by visible label, type after a click, accessible-name lookup, native-select-only select).
- The seed check (0.23 on): the first 3 records of every list carry each kind of sub-list the recording shows. It was
  added after the visual judge opened a first record with empty tabs, and its 3 equals the crawler's row count. The
  reach walk's own budget (pages of a list's first 3 rows always explored) uses the same number; since 0.51.3 a row's
  place no longer decides whether a screen counts as reached.
- 0.51.3's changes. Its task drafts keep every labelled field and picked option of a workflow recording, and an attach
  dialog becomes an attach step; V15b names a created task that drops a recorded attach. These were motivated by a
  task-quality loss traced, in part, by comparing the plugin's tasks with a sealed reference task. The fix pass also
  covers screen types never scored. All three read only the recordings, the task files and the seed.
- The second 0.51.3 round's two changes (the privacy reviewer asked for when the fidelity review closes; the inert
  probe no longer skipping bold link-coloured values) were motivated by one scored build in which the evaluation
  suite's crawler did not reach a screen whose recorded entry, a bold link-coloured value, had no handler. Both read
  only the clone, the trace's screen list and the recording frames.
- The third 0.51.3 round's change (the task brief also prints the privacy reviewer's spawn line) was motivated by a
  development build's agent roster (no privacy reviewer launched), not by a score. It reads only the hooks' agent
  count and the review files.
- The fourth 0.51.3 change (the walker names a label-wrapped field by the label's words only) is one more walker fix
  made where it disagreed with the validator on scored tasks: a development build's three tasks failed the validator's
  step replay ("no visible element with this name") while passing the walker. The rule is the browser's accessible
  name (checked against Chromium's accessibility tree), not the validator's code; on that build's clone the fixed
  walker fails the same three steps.
- A drafted rule (an eval may not compare typed words the goal never states) was dropped before release: replayed on
  four stored builds' tasks, it flagged three tasks the validator accepts and none it rejects, so it would only have
  sent the builder to rewrite valid tasks. It was not tuned toward the validator.
- 0.51.3-clean2's notice step was motivated by a scored loss on the DME app (the task judge preferred the other
  build's tasks, which graded the recorded clear the plugin's tasks left out), so DME results are in-sample for this
  version, as prior auth already was. The fix reads only the recordings' OCR text; its patterns are English grammar
  for a confirmation, not any app's or the evaluation suite's wording. Its context rules (one line, not scrolled
  into view, not a relative clause or a history row, not a document view just opened) came from an adversarial
  review's synthetic cases; the document-view rule was narrowed to a just-opened screen after it dropped two real
  clears in these development recordings; three review rounds in all. Before release it was swept over 50 distinct
  recordings (the three HealthAdminBench apps, the other development apps, and the held-out OpenApps Maps and Shop):
  21 notices, all real confirmations, none in the held-out apps, and with notices set aside every recording's full
  step trace is identical to 0.51.3's; the held-out apps' task drafts are byte-identical to 0.51.3's.

## Kept, and aligned with the evaluation suite's task checks and task judge
These encode general rules of a valid, gradable task, but their implementation or wording was aligned with the
evaluation suite. Removing them would remove the plugin's task checks and task guide; they stay, and task-validity,
eval-rigor and task-quality results must be read with them in mind.
- The wrong-value, wrong-record, dropped-step and other-task replays (V4, V4c, V5, V8). 0.44.2 rebuilt them to mirror
  the task validator's other-option, other-text, other-match (a click on the next of several same-named controls),
  drop-step and cross-task rules, and 0.44.1-0.44.2 fire-tested the plugin's checks to go RED on the same steps as the
  validator on scored builds.
- The golden walker's click lookup order (button, link, menu item, tab, then label and text; the first kind with a
  visible match wins) matches the validator's step-replay order. It was set so a reference solution the walker passes
  also replays there.
- Grounding (V12): a typed or picked value must be in the goal, the reset state, or a screen shown before it is
  typed. This is the same rule as a validator gate, and its message shares wording with that gate's message; it was
  added in 0.23, when the task rules were first executed against the evaluation suite.
- The task guide (the tasks hook text, SKILL.md, the stage-3/tasks references, the fix pass's task-critic step and
  the recorded-work coverage messages) states the same four task-design
  criteria as the task-quality judge's prompt: some task covers the whole recorded workflow end to end, the goal
  leaves the decision to the agent, a graded check for every recorded state change and the decision, a rubric for
  free text. Most of the guide's wording of these was written after that prompt existed. The build request both arms
  get states only "end to end" and the free-text rubric.
- 0.51.3 removed the guide's paragraph on reading a decision with its negation (the counterpart of the removed
  opposite-decision run).
- 0.55.0's task standard and task_lint were written after the prior-authorization task-preference losses of earlier
  scored builds and against the four task-judge criteria above (task-quality results there are in-sample).
- 0.55.0's advice rows (check_tasks, task_lint, walk_golden) end in "(advice: no scored column)", text the building
  model reads; it names the evaluation's columns. 0.56.0 rewords them to "(the task stays checkable)".
- 0.56.0's task standard edits (full recorded shape, no label giveaway, no delete-to-replace) were written after
  reading the scored losses of 0.55.0's builds on these apps (in-sample).

## Shared code, the other direction
The evaluation suite reuses plugin code: its task validator executes the plugin's eval functions (including the
plugin's `lower()`/`norm()` query extension), one task-judge input rule and a brand pattern were copied from the plugin,
and its count of goals that dictate the decision uses the same token-subset rule as the plugin's `decision_in_goal`
(plugin first).
Its step replay also carries near-verbatim copies of `run_episode.py`'s hit-test probe and its role/label/text
locator order (in the plugin since 2026-10-15; the validator file dates from 2026-11-11).

## History
Comments and changelog lines naming the evaluation suite were removed in 0.48.1 ("for publication"). The public history
starts at 0.56.2; earlier history is not published.

## 0.52.0 (the 0.51.3-clean2 line, clean2.0 to clean2.8; scored for an earlier draft of the paper)
Every change in this line was designed from a per-row loss ledger of scored builds on the three HealthAdminBench apps,
the same apps the paper reports, so those results are in-sample for this version. The changes read only the
recordings, the clone, its task files and seed, and the build's own clock and spend; none copies, imports or reads the
evaluation suite, its reference tasks, reference screens or identifier lists. The scored builds ran the frozen tree
`plugin-v0513c28-frozen`, which matches 0.52.0 in every skill, agent and hook (byte for byte, or by AST for
Python files).

## 0.53.0 to 0.56.0
Every change from 0.53.0 to 0.56.0 was also designed after seeing scored builds on the same three HealthAdminBench
apps. The previous draft of the paper reported builds of the tree that 0.56.0 matches, so those results are in-sample
for this version too. CHANGELOG.md describes each version's changes. Unlike the 0.52.0 section, this one does not audit what
these changes read.

## 0.59.0 and 0.59.1
0.59.0 removes the personal-data hiding (replacement data, the personal-data scans and holds, the `phi-reviewer`
agent, including the privacy-reviewer items of the 0.51.3 rounds above) and makes the four behaviour changes
CHANGELOG.md lists for it. Nothing in it was chosen from scored results. 0.59.1's three fixes (reach's own server, the brief's label parsing, the state header in
`compare_sheet.py`) were found by reading the check logs of two development builds on the prior authorization and DME
apps, not from scores; each fix reads only the clone, its briefs and its seeded state.

The scored builds of 0.59.1 (Claude Haiku 5.5, Sonnet 5.5 and Opus 5.5, medium effort, on the same three apps) ran the
frozen tree `plugin-c23-0591-frozen` (development commit 7e07adb). It matches 0.59.1's `bench-clone/` file for
file: the same 126 files; every Python file is equal by AST once comments, docstrings and the `pass` lines that stand in
for some docstrings in the frozen copy are removed, and every other file (skills, agents, hooks.json) is byte for byte
equal except `bench-clone/README.md` and the `homepage` and `repository` fields of `plugin.json`. These are the
builds the paper reports, so its results are in-sample for this version too.

## 0.59.2
0.59.2 renames the `verify-benchmark` skill to `validate-benchmark` and the `verifier` agent to `validator`, the names
the paper uses. Instructions change only in these two names, and no check or threshold changes; the frozen tree above
matches 0.59.1, not 0.59.2.

## 0.59.3
0.59.3 is 0.59.2 with install notes that no longer assume a private repository; no instruction, hook, script, check
or threshold changes.
