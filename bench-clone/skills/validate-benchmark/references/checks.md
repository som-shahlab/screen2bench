# What each check means when it is RED

Every RED line names the route, control or task and the evidence (value, screenshot path). Fix the app; never the check, the task, or a threshold without the user's say-so.

## check_env.py

| RED | Meaning | Usual fix |
|---|---|---|
| reset hash differs | Two resets with one seed gave different states | Something reads time or unseeded randomness at reset; build state only from the seed |
| mutate+reset differs | A golden walk then reset doesn't restore the start state | Reset is missing some state (drafts, logs, UI prefs, server caches): replace it whole |
| clock round-trip | The clock set isn't reflected in state | Store the clock in state; read "now" only from it |
| nondeterministic source | A wall-clock or random call (list in build-environment `references/contract.md`) in `source_globs` | Route through the contract clock or a seeded generator |
| debug param changes page | A `debug_params` entry changed visible text or inputs | Gate debug/prefill code behind an env var that defaults off |
| broken value | NaN, undefined, null, Invalid Date or [object Object] on screen | Fix the formatting or the seeded data |
| console error / overflow / duplicate id | As named | Fix the error; fit content at the viewport; make ids unique |

A different seed giving the same state is only a warning: the seed may be ignored.

Every route's first load is timed cold and warm. With `load_budget_ms` set in the config, a route over budget is re-timed alone at the end and is RED only if it breaches again; without it, timings are logged as info.

## walk_golden.py

| RED | Meaning | Usual fix |
|---|---|---|
| step not found | No visible control with that text (or label, or icon button's accessible name). The line names the page the walk is on and the app file that draws the name, or that no app file holds it | When a file draws it, an earlier step must open that screen with a working visible control; otherwise copy the name from `names.py --route <path>` |
| option clicked | The step clicks the text of a native `<select>`'s option | One `select` step naming the field and the option (the line gives it) |
| fill on a non-text control | The step fills a native `<select>`, a checkbox or radio, or a wrapper or in-page list that takes no typed text | A `select` step, a click, or a fill on the text input itself (the line says which) |
| ambiguous step | Several visible controls share the text, or a copy scrolled out of view inside the target's own dialog or scrolling panel shares it (an agent sees both once it scrolls there; copies in the target's own scrolling list or in another pane are a WARN), or the step picks a different element read by accessible name, with disabled controls left out, or grouped by control kind | Give the target a text no other control shares; an `nth` must pick the same control under every reading and whether or not off-screen copies are counted (when every copy sits in one scrolling panel, `nth` counts them all, in view or not) |
| covered | Another element is on top of the target's centre | Remove the overlay, or close it the way the recording does |
| too small | Under `min_target_px` screen pixels | Enlarge it (remember zoom) |
| golden fails eval | The walk finished but an eval failed | The UI doesn't write what the eval reads: fix state, never the eval |
| empty state passes | Doing nothing already passes evals (created: any eval; ported: all) | Reset seeds a satisfied state, or an eval checks nothing the task changes |
| navigation-only passes | Clicking links and tabs alone passes evals | An eval credits arriving on a page; evals must check what the task changes |
| over 80% of cap | The golden path uses most of `max_steps` | Recompute the cap (build-environment `references/tasks.md`) or shorten the path the way the recording does it |
| wrong answer credited | A wrong final state still scores 1.0: a golden prefix, an item dropped, `value:` changed, `foreign:` on another record, `duplicate:`, `flag:` another task's status or record added here (kinds: walk_golden docstring). RED; WARN for a proven port | Check the item, its values, record and count; guard what the task must leave alone |
| entry never read | An entry the reference solution typed, which the goal or the empty state names (a recipient, a number, a code), can be changed to a wrong value and the solution still scores 1.0 (a search stored only in an unread log is skipped). RED (proven port: WARN); `"unread_waiver": "<reason>"` logs it | Add a rule that reads it; leave composed free text (a note) to its rubric |
| counterexample | A `clone/counterexamples/*.json` (`{task, golden, expect, why}`: `golden` is the run's UI steps, replayed from reset; `expect` fail\|pass) gets the wrong verdict | Fix the evals |

A wrong extra item beside the right one is WARN ("superset"): use equality if the goal says *only*. `"wrong_answer_waiver": "<reason>"` skips the wrong answers (logged; blank is RED); `--no-wrong` for one run.

**Mode is inferred:** a proven port (input task file under config `task_source` has evals equal to the clone's) gets WARN; anything else is authored and gets RED, whatever is declared. `check_tasks.py` uses the same rule. **Equivalent formats (WARN):** a typed value read by an eval, rewritten another equivalent way (case, phone or date punctuation, choices reordered), must still pass. **`--changed [REF]`** re-walks only tasks a change touches, while building; DONE needs a full walk.

## sweep_controls.py

Each control is clicked at its centre (a link wrapped onto two lines: the centre of its larger piece), from a fresh reset and a new browser context (no cookies or localStorage a previous check wrote), in every state. States: clean (the route as loaded), each overlay a click opens (dialog, menu), the controls a tab inside an overlay adds (`dialog tab`, printed `Opener > Tab > Name`), the overlay an item inside an overlay opens (`dialog in menu`, `Opener > Item > Name`), typed_cancel, esc and back.

| Label | RED? | Meaning |
|---|---|---|
| ANSWERED, DISABLED, SELF | no | Visible effect (a stub message a frame shows counts); visibly disabled and cited; link to exactly the current URL or an in-page `#id` anchor (`href="#"` and `#/route` links are clicked), an already-selected radio, option or tab (`aria-selected`/`aria-checked`), or a click that changes nothing visible on a control marked as the selected one of a set, or inside a row so marked (read at the click) (`aria-current`, or a class `active`/`on`/`selected`/`current`/`sel`, alone or as a suffix such as `row-on`, on the only such control among its peers, the same tag sharing a class; not a toggle (`aria-pressed`, switch, checkbox), not an option or menu item, whose `active` class is a keyboard highlight), or a click that changes nothing and calls `history.pushState` to the URL already shown (a button that opens the screen that is open) |
| WARN | no | Native `<select>` (options invisible in screenshots), Esc left an overlay open, a cited disabled control painted live, or a control with no ARIA role or accessible name: review |
| UNCITED | yes | Disabled without valid evidence (below) |
| EMPTY | yes | A tab or overlay opens with only headings, tabs, Close and its name; `clone/empty.json` (`disabled.json` format) may cite a frame showing it empty |
| SILENT | yes | Nothing visible changed (Refresh, Restore, Select All, Clear and a search button are WARN instead: with nothing to do, a working one changes nothing either; give them something to do in a task state if they matter) |
| STUB | yes | Only a "no rights" / "not available" / "not included" / "coming soon" message no frame shows |
| COVERED, SMALL | yes | Centre hits another element; under `min_target_px` (a checkbox or radio counts its `<label>`, which toggles it too) |
| ERROR | yes | Console or page error |
| NAMED | yes | The control's `aria-label` differs from its own visible text, or from its `<label>` text for a field (case, spacing, a trailing `:` and a lone required `*` aside): agents and golden steps read one name, the accessibility tree the other. An icon-only control (no text, or only a glyph such as `x`, `×` or an arrow) is named by its `aria-label` and never flagged. Fix: remove the `aria-label`, or make it equal the visible text |
| DEAD | yes | A text field focuses at its centre, but a click elsewhere in its visible box (a painted wrapper or cap within 40 px, like a search icon; a wrapper's own padding around a field that draws its own border does not count) leaves it unfocused. Fix: wrap the box in a `<label>`, or focus the input on mousedown in the box |

Every disabled control needs an entry in `clone/disabled.json`, `{"<route>": {"<name>": {"evidence": "frame <video>_t<ms>.jpg" | "user: <answer>"}}}` (an overlay control as `"Opener > Name"`), else UNCITED. A cited frame must show the name faint (contrast under 0.6 of the 6 nearest texts), else UNCITED (WARN without OCR). A cited control painted like the 6 nearest enabled controls (0.6+ of their ink) is WARN "painted like the enabled controls next to it", unless its own disabled styling greys it (removing `disabled` raises its ink 25%+ or changes its fill); the selected tab or current view is exempt. Grey it as recorded, or enable it.

The settle wait after each click is capped at `latency_ms` from the config, else 1.5 s.

By default every route is swept at the first task's seed. Also sweep the states agents actually start in: `--task-start TASK_ID` (repeatable) resets to that task's seed, id and clock and sweeps its start page; `--seed N` (repeatable) sweeps every route at another seed. Start states with the same route, visible text and controls are swept once. Each `--task-start` task with a golden path is also replayed step by step: at each step that shows controls no swept state has shown (a row or button the task creates; a page of another entity counts as the same page, by its URL with digit segments and the state's id-like `id`/`slug`/`*_id` values (with a digit, `-` or `_`) generic), that state is reached again from a reset plus the steps before it and swept, tagged `[task ID step N]`; an open dialog is checked in place, including a modal an earlier step opened that is still open on screen (the page under its shade is not swept; a closed drawer moved off screen is not a modal). `--no-waypoints` skips this. Before each check, and before a waypoint's controls are listed, the sweep waits out the page's pending one-shot timers (up to 10 s, e.g. a toast an earlier step left), so a toast that vanishes is not read as the control's effect; a poller that re-arms itself with no user input in between is not waited for. `--control NAME` (as printed, e.g. `"Send fax > Cancel"`) re-checks one control after a fix.

Screenshots of every RED control and a CSV per route are in `clone/evidence/sweep-<time>/`.

## compare_sheet.py --pair: top band

Per screen, the first horizontal band at the top of the recording's key frame (a header or app bar: its fill differs from the body's by more than dE 10, at most 25% of the height) is compared with the clone's: `RED band <sid>: frame <h>px <hex> top band, clone none` when the clone lacks it, the reverse when only the clone draws one, and the clone's band when its height differs by more than max(8 px, 25%) or its fill by more than 32 a channel. When the closest key frame shows no band, the first of the screen's other key frames that does is used. A clone band equal to one the key frames of 2 or more screens show is the recorded chrome, and then only a missing band is RED. A key frame with a dialog open over a dimmed page, or recorded scrolled below the top (content cut by the top edge), says nothing about the band: a screen with such a frame and no frame showing the band, or whose clone shows a dialog, prints `band <sid>: not compared (<why>)`, never RED. Two or more screens of one run with the same fault give one `RED shell band: N screens ...` line: app-wide chrome lives in the shared shell, so fix it once there.

## check_tasks.py

One golden walk per task from its start, then offline checks over the whole task set.

| Line | RED? | Meaning and fix |
|---|---|---|
| `i credits j's work` | yes | Task i's evals score 1.0 on task j's golden final state, so doing j (or the wrong record) solves i. Make i's evals check its own record and value. A run that does only j must fail i, so a task whose goal contains another's work is merged into it or made to differ (another record or value); `"includes"` excuses nothing. Proven port i: WARN, a deviation to report |
| `golden walk failed` | yes | Its final state is not the task's work; `walk_golden.py` names the step |
| `picks an option from the native <select> ... that the goal does not name` | yes | A native select's option list is drawn outside the page and never appears in a screenshot, so the agent cannot see the choices. Build the control as the recording shows it once opened, its options drawn on the page, and walk it with click steps. The goal never lists the options and never names the one the golden picks. Proven port: WARN |
| `value ... is not in the goal or on any screen so far` | WARN | A value an eval compares that a golden `fill` or `select` enters appears in neither the goal nor any screen the walk showed up to that step (all frames; case, whitespace and, for digits, punctuation ignored, never joined across cells or lines; dates in any common form). A template answer counts as known once its words missing from the goal are on a screen ('Review charge 1078.81' after $1,078.81 is shown). An `==` literal counts only as the whole entered value. Not checked: free text no jmespath eval compares, and the synonyms of an OR'd `contains()` rubric. Fix: put the value in the goal or on a screen, or make the golden path visit the screen where the agent looks it up; an audit decides which |

## check_ui_text.py

Collects the visible text of buttons, links, tabs, menu items, column headers, headings, labels, legends and placeholders on every route and on every screen of every golden path (`--no-golden`: routes only). A string that is a state value, or only state values, numbers and dates, is data and is skipped. Each remaining string must appear, words in order, in one recording frame's OCR (an OCR slip of one letter in 5+, two in 9+, is tolerated) or as a whole entry of `clone/UNRECORDED.md` (a table cell, a `backticked` or "quoted" string, or a line's text before its first colon or dash; a word that only occurs in a question or answer does not count); otherwise WARN `appears in no recording frame`. Fix: copy the frame's wording, or ask the user and record the string with the answer in `clone/UNRECORDED.md`.

Recorded values: frames of each `clone/trace/screens.md` screen are OCR'd at each select, combobox, menu button and tab list; a word no option offers is WARN (RED on a task start). Frames not lined up with the clone (2 of 6 nearby texts within 40 px), numbers and data pickers are skipped.

Frames come from `clone/frames/<video>/index.json` (trace-recordings' `extract_frames.py`); OCR runs once per frame (Apple Vision on macOS, else `tesseract`) and is cached in `clone/frames/<video>/ocr.json`. No frames or no OCR engine: ERROR. It cannot see layout, colour, enabled state, or recorded text the clone is missing.

## ship_check.sh

`bash ship_check.sh PROJECT [--fast]`. No server. Nothing local-only ships: one `<check>: GREEN|RED` line per check, then `gate: GREEN|RED` and `RESULT: GREEN|RED log <path>`, logged to `clone/evidence/ship-<short HEAD>.log`. `--fast` is the check to run early in a build; only the full run that gates.py makes counts for DONE.

- `never_ship`: recordings-derived build material is RED by path whatever its text: `clone/frames/**`, `clone/raw/**`, `clone/private/**`, `inputs/**`, `clone/evidence/**`, any video or audio and any `ocr.json`, when tracked (`git rm -r --cached` it) or on disk but not git-ignored (the RED names the pattern to add to `.gitignore`).
- `frame_copy`: an image with the same bytes as an extracted frame is RED: a pasted frame is no rebuilt screen. Rebuild it as DOM.
- `secrets`: an API key or token (Anthropic, OpenRouter, other `sk-` keys, GitHub, AWS, Slack, a private key) in the tree or anywhere in the git history is RED, printed as file:line and class, never the value. Remove it; a hit in history needs the history rewritten before anything is pushed.

## Speed tooling

Rarely needed tools (milestones, validation_report, rank_check, fidpack, fidbisect) are in `optional-tools.md`.


Each script's header has the full flags. Servers start from `clone/config.json` `server_cmd` (`{port}` substituted; default `python3 server.py --port {port}`). Busy ports are refused, and only the servers a script started are stopped.

| Script | Use |
|---|---|
| `verify_sharded.sh --sha REV --ports "P1 P2 P3" [--routes "/a /b"]` | Every check on a `git archive` copy of one commit: pytest `-n` (if `tests/` exists), then `check_env` and `walk_golden` (in parallel on P1 and P2 with 3+ ports, one after the other on P1 with 2), with routes, plus one `task-starts` item covering every task's start state, swept across the remaining ports. A RED route is re-swept once alone and listed as flaky if it passes. Writes `clone/evidence/verify/verify-<sha>.txt` ending in `RESULT: GREEN\|RED`; the tree copy stays outside the project, in a private dir (`$BENCH_CLONE_TREES`, else `$TMPDIR`, else `~/.cache`); exit 3 means infrastructure (busy port, dead server), not a verdict |
| `ci_watch.sh [--fp-base RUN --fp-glob G]` (under `nohup`) | Per-commit background CI: runs `verify_sharded.sh` on every new default-branch HEAD (plus a fidpack diff if `--fp-base` is set) and caches `clone/evidence/ci/<sha>.txt`. Commits that change only `*.md` inherit the last result. Idles until some task at HEAD has evals and a golden path; starts runs at least `--min-gap` apart (default 600 s); waits while memory is above `--max-mem-pct` or CPU idle (from the load average, readable inside a sandbox) is below `--min-cpu-idle` (default 10). An infrastructure failure is retried twice (`--infra-wait`, default 30 s), then written as `RESULT: ERROR`, which is never inherited and is retried on the next pass. To avoid re-running a base suite, read `<sha>.txt` |
| `commit_units.sh UNIT OWNED_PATH...` | Commits one unit's changed files under its owned paths as `unit:<UNIT>`, under a lock on `.git/bench-units.lock` so parallel units commit one at a time, with `git commit --only` so a file anyone else staged is never swept in. Refuses unless the git hooks are exactly what `git_hooks.py install` writes, inside the repo's git dir; the hooks then block any `sk-ant-` API key (file:line, never the value). Runs git with inherited GIT_DIR/GIT_INDEX_FILE/GIT_CONFIG* unset. Refuses an owned path outside the repo or the repo root, and a conflict marker. One verdict line, last: `COMMITTED <sha> <n> files`, `NOTHING <unit>` or `REFUSED <reason>` |
| `release_chain.sh [--rev REV]` | Ships the newest first-parent commit whose `ci/<sha>.txt` is GREEN: `git archive` tree → `release.sync_cmd` → `release.deploy_cmd` (`{sha}`, `{full_sha}`, `{tree}` substituted) → health reports that commit → no-login GET of `release.public_url` returns 200 (no SSO redirect or login page; extend with `release.login_markers`). Logs to `clone/evidence/release/`. If it ships an older commit than HEAD it says so |
| `done_check.py` | The finish line: HEAD's CI GREEN, public no-login 200, every `clone/REPORT.md` heading present with content, optional `release.harness_export_check` exits 0. Writes `clone/evidence/done-<sha>.log` listing each failure |

### fidelity.py

`python3 fidelity.py [--task ID ...] [--routes-only] [--base-url URL]`. Pairs a recorded frame with a clone screenshot: each golden step anchored to a trace line (the step's own `"trace": {"video", "frame"}`, else its milestone's `trace`) is replayed and its after-step screenshot paired with that line's `frame_after` (else the next line's frame); each `clone/trace/screens.md` route's start screen is paired with the best of that screen's frames (all cited frames plus trace frames on that screen, chosen by interface-word F-score with the clone screenshot; `frame_choice: best_of_N`, with the runner-up and the first-cited frame's scores kept). The frame is resized to the clone viewport, then per pair: **recall** (share of the frame's OCR interface words, data masked as in check_ui_text, found in the clone's OCR with the same OCR-slip allowance), **precision** (the reverse), **layout** (OCR lines matched by text: median centre offset px and share within 24 px), **ssim** (grey SSIM, 7x7 window, at viewport size) and **token_fscore** (unmasked OCR token F-score, the harmonic mean of token precision and recall). Coverage: screens.md routes that load (page text differs from an unknown route's), distinct trace action targets present as a control name on some route or golden state, and trace lines anchored by a golden step (reported only: anchors are per milestone).

Writes `clone/evidence/fidelity.json` (pairs, screens, coverage, medians and IQRs) and `clone/evidence/fidelity-<ts>/` (`pairs/*.png`, recording left, clone right; `REVIEW.md`, worst recall first, with the missing words). A pair whose frame shows another state (under 0.2 of its data words in the clone AND a dialog or scroll that differs) gets `state_mismatch` reasons; `totals` exclude those pairs and `totals_all` include them. RESULT is GREEN, or WARN when any same-state pair's recall is under 0.8 or screen/control coverage is under 1.0; no RED until thresholds are calibrated on real builds. Fix a low pair by opening its PNG: missing words are recorded labels the clone renamed or lacks; a low within-24px share is a moved element. Recorded data the clone does not hold (a different patient) is not masked and reads as missing words; colour shows only in SSIM.

