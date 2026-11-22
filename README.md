<div align="center">

# Screen2Bench

**Screen recordings in. A faithful, verifiable benchmark for computer-use agents out.**

A Claude Code plugin, packaged as `bench-clone`: five skills, six specialized agents, hooks that enforce the stage
order, and deterministic checks.

[![version](https://img.shields.io/badge/version-0.56.2-1f6feb?style=flat-square)](CHANGELOG.md)
[![Claude Code plugin](https://img.shields.io/badge/Claude%20Code-plugin-555555?style=flat-square)](#quick-start)
[![Python](https://img.shields.io/badge/python-3.11%2B-555555?style=flat-square)](#requirements)
[![license](https://img.shields.io/badge/license-all%20rights%20reserved-555555?style=flat-square)](LICENSE)

[Quick start](#quick-start) &nbsp;·&nbsp; [Results](#results) &nbsp;·&nbsp; [How it works](#how-it-works) &nbsp;·&nbsp;
[What you get](#what-you-get) &nbsp;·&nbsp; [Inside the plugin](#inside-the-plugin) &nbsp;·&nbsp; [Citation](#citation)

</div>

<br>

<p align="center">
  <img src="docs/images/pipeline.png" alt="Screen2Bench in three stages: process the recordings, build the clone, write the tasks; the output is a resettable clone with verifiable tasks" width="100%">
</p>

Screen2Bench rebuilds a web application from 1 to 10 screen recordings of people using it. The result is a
benchmark environment: an interactive clone that resets to the same seeded state before every episode, tasks
whose outcome a script checks in that state, and checks that test both the way an agent will experience them.

It needs no access to the original software: no source code, no URL, no installation, no login. You can therefore
benchmark agents on software you cannot hand them, such as licensed or access-restricted clinical systems, provided
you are authorized to reconstruct and use it.
Screen2Bench was developed on prior authorization, appeals and denials, and durable medical equipment (DME)
applications from [HealthAdminBench](https://github.com/som-shahlab/health-admin-bench).

Paper: *Screen2Bench: From Screen Recordings to Faithful and Verifiable Computer-Use Benchmarks*. It will be linked
here once it is public.

## Why Screen2Bench

Claude Code on its own falls short in four places that matter for a benchmark. Screen2Bench adds a mechanism aimed
at each, and the paper measures each one.

| What Claude Code does on its own | What Screen2Bench adds | Measured by |
|---|---|---|
| Drops or rewords interface text | A brief per screen type with the exact strings; no write to the app until every recording has been surveyed | Text match |
| Looks at one or two screenshots of its own clone | Critics that did not build the screens compare them with the recordings | Visual preference, visual similarity |
| Tests each validator on its golden path and at most one usual wrong answer | Runs that do nothing, only navigate, or change any one value they enter must fail | Working tasks, check strength |
| Can leave entered values unchecked | Every typed or selected value the clone stores must be read by a check, and every value the agent enters must appear in the goal, the starting data or a screen shown before it is entered | Working tasks, check strength |

## Results

On the three HealthAdminBench applications, Claude Code with Screen2Bench beat Claude Code alone in **63 of 72
comparisons**, tied 7 and lost 2. It won every comparison on visual preference and text match.

Both arms received the same recordings, the same request, the same model (Claude Haiku 5.5) and the same reasoning
effort. Each application got two plugin builds and two plain builds, giving 12 plugin-versus-plain pairs, each
compared on six measures.

| | Measure | What it asks | Win | Tie | Loss |
|---|---|---|:-:|:-:|:-:|
| **Environment** | Visual preference | Which clone looks more like the recording, per a blind judge model? | 12 | 0 | 0 |
| | Visual similarity | How close are the pixels: content regions, color (CIEDE2000) and structure (multi-scale SSIM)? | 11 | 1 | 0 |
| | Text match | How much recorded interface text appears in the clone, at a similar position? | 12 | 0 | 0 |
| **Tasks** | Task preference | Which task set better covers and grades the recorded workflow, per a blind judge model? | 10 | 2 | 0 |
| | Working tasks | How many tasks reset cleanly, accept correct runs, reject wrong ones and ask only for values the agent can see? | 10 | 0 | 2 |
| | Check strength | What share of typed or selected values does a deterministic check read? | 8 | 4 | 0 |
| | **All measures** | | **63** | **7** | **2** |

<p align="center">
  <img src="docs/images/fidelity-pa.png" alt="The coverage and authorization screen of prior authorization: the original application on top, the plain Claude Code build bottom left, the Screen2Bench build bottom right" width="100%">
</p>
<p align="center"><sub>The same prior authorization screen in the original application, a plain Claude Code build and a
Screen2Bench build (second build of each, Claude Haiku 5.5). On this screen, the judge preferred the Screen2Bench
build to both plain builds.</sub></p>

<details>
<summary><b>The other two applications</b></summary>

<br>

<p align="center"><img src="docs/images/fidelity-denials.png" alt="The remittance work list of appeals and denials: original, plain build, Screen2Bench build" width="100%"></p>
<p align="center"><sub>Appeals and denials: the remittance work list (second plain build, first Screen2Bench build).</sub></p>

<p align="center"><img src="docs/images/fidelity-dme.png" alt="The orders screen of DME: original, plain build, Screen2Bench build" width="100%"></p>
<p align="center"><sub>DME: the orders screen (first build of each).</sub></p>

</details>

What the numbers look like on the screen:

- **Every entered value is checked.** On every plugin build, a check reads every typed or selected value, so an
  agent that types or selects one wrong value, other than free text such as a note, fails the task. On half of the
  plain builds, some of these errors pass.
- **Working tasks where plain builds had none.** On DME, each plugin build wrote 2 working tasks; neither plain
  build wrote a working one.
- **Screens an agent can reach.** On DME, each plugin build reached 9 of 10 reference screens with a confident
  match; the plain builds reached at most 1. (Reach is reported, not scored as a win or loss.)
- **Text that matches.** The widest gap is text match on prior authorization: 0.74 for the first plugin build
  against 0.13 for the second plain build.

<details>
<summary><b>Decision rules and scope</b></summary>

<br>

- **Pairs.** Each of an application's two plugin builds is compared with each of its two plain builds: 4 pairs per
  application, 12 in total, 72 comparisons over six measures.
- **Preference measures.** The judge is Claude Sonnet 5.5, a different model from the builder, and is never told
  which build made what. It answers in both orders to mitigate position bias. The plugin wins at a preference share
  of at least 0.65 and loses at 0.35 or less.
- **Visual similarity and text match.** The higher score wins, and the pair ties when the two scores differ by at
  most 5% of the larger one.
- **Working tasks.** The plugin wins with strictly more working tasks.
- **Check strength.** The plugin wins with a strictly higher share of values read.
- **Robustness.** A win on working tasks or check strength must also survive small changes to the measure
  (loosening one task check; counting free text among the values to read), or it counts as a tie. Special cases cover builds that leave a measure little to score.
- **Same request and limits.** The request asks every build for a resettable environment and tasks drawn from the
  recorded work, each with a goal, step-by-step instructions, a golden path and a validator with at least five
  checks or rubrics, under which a run with the usual wrong answer scores under 60%. All builds run under the same
  time and resource limits. Every plugin build reached them before all four completion criteria held, so each was
  scored as it stood.
- **Scope.** [PROVENANCE.md](PROVENANCE.md) records that the plugin was developed on these same three
  applications, so the results are in-sample.

</details>

## Quick start

```bash
claude plugin marketplace add som-shahlab/screen2bench
claude plugin install bench-clone@bench-clone
```

Start Claude Code inside an empty folder for the clone, then hand it the recordings:

```
/bench-clone:clone-from-videos ~/recordings/*.mp4
```

The skill reads its settings from your request: whether to port tasks from an existing benchmark or write new
ones, the budget, and whether real people appear in the videos. It decides what the request leaves open with the
default that stays faithful to the recordings, and lists each assumption under *Open questions* in `STATUS.md`
(with a person present on a large clone, it may ask one batch of questions instead). Then it leads the build to a
closed-out clone. A clone that fits one context (up to about 40 screens) follows the single-session playbook, in
which the session leads the agent team directly. A larger clone runs through the plugin's `build` and `check`
workflows. If the
session is resumed or compacted, the hooks re-show the playbook and the build's state, so it continues where it
stopped.

To run and audit agent episodes on the finished clone, use `/bench-clone:verify-benchmark`.

To check the install, open a new session: `/bench-clone:clone-from-videos` should resolve, and
`bench-clone:builder` should be listed among the agent types. While the repository is private, `marketplace add`
uses your git credentials (for example `gh auth login`). From a local checkout, run
`claude plugin marketplace add /path/to/checkout` instead.

### Requirements

- Python 3.11 or newer, and `ffmpeg` on `PATH`. On Linux, the name checks also need `/usr/share/dict/words` (for
  example the `wamerican` package); macOS ships one.
- An OCR engine for the personal-data scans: Apple Vision (through `pyobjc-framework-Vision`, on macOS) or the
  `tesseract` binary. Without one, the scan reports RED. Scanning PDFs also needs poppler's `pdftotext` and
  `pdftoppm`.
- From a checkout of this repository: `pip install -r requirements-dev.txt && playwright install chromium`. These
  are the versions the tests pass on; Playwright 1.42 matters for the CSS-zoom checks.
- Agent episodes call an OpenAI-compatible endpoint (OpenRouter by default, `OPENROUTER_API_KEY`).
- The workflow tests need Node.js; they skip without it.

## How it works

A build runs in three stages: (1) recording processing, (2) environment reconstruction and (3) task generation.
The Claude Code session orchestrates: it follows the skills' playbook, delegates work to specialized agents, and
runs scripts for everything that needs no model, such as frame extraction, browser replay, crawling and
environment checks. It starts writing tasks while the critics review the screens. In a single-session build, hooks
hold the order where it matters most: no app code before the recordings have been surveyed, and no reach runs or
full checks before every screen group has been compared with its recording.

The action trace from stage 1 (screen, action, visible effect) serves as both the build spec and the test oracle.
In the single-session build, and for every agent episode, the agent that makes the work is never the one that
checks it:

| Stage | Made by | Checked by | Gate |
|---|---|---|---|
| Environment reconstruction | `builder` agents, one unit each | `critic` agents, read-only | `check_env.py`, `sweep_controls.py`, `check_ui_text.py`; `fidelity.py` (advisory) |
| Task generation | one `task-builder` per recorded workflow | a `task-critic` that did not write the set | `check_tasks.py`, `task_lint.py`, `walk_golden.py` |
| Done | the orchestrating session | a `verifier` that did not build the work | `done_check.py`, `validation_report.py` |
| Episodes | `run_episode.py` | an `auditor` per episode | step-level evidence: screenshot, the model's own words, click replay |

A clone is called verified only with a GREEN script log on the current commit. Everything else is listed under
UNVERIFIED in `STATUS.md`.

## What you get

```
your-clone/
├── server.py               serves the clone and the environment contract below
├── app/                    the rebuilt screens
├── data/seed.json          the seeded state that every reset restores
├── tools/                  the contract tools and golden-path replay
├── CONTRACT.json
├── STATUS.md               the scoreboard; anything without a GREEN log is listed as UNVERIFIED
└── clone/
    ├── tasks/*.json        goal, golden path and evals, in HealthAdminBench's JSON format
    ├── REPORT.md           the final report
    ├── VALIDATION.md       one row per check, with its newest log
    └── evidence/           GREEN logs (kept local, never shipped)
```

Every clone serves the same four-endpoint contract, so any harness can drive it:

| Endpoint | Does |
|---|---|
| `GET /__bench/health` | Names the contract, the git commit being served, and the app |
| `GET /__bench/state` | Returns the whole app state as JSON; this is what evals read |
| `POST /__bench/reset` | Replaces all state with the seeded initial state; the same seed gives identical state |
| `POST /__bench/clock` | Sets the app clock; the app reads "today" and "now" only from it |

The checks test the clone the way an agent meets it: screenshots at the agent's viewport and clicks at screen
coordinates.

A task Screen2Bench wrote, from the first appeals and denials build in the paper. The goal leaves the decision to the
agent; the validator checks the route in the final state and gives every wrong route less than full credit:

<p align="center">
  <img src="docs/images/sample-task.png" alt="A generated appeals and denials task: the goal, what is left to the agent, the 13-step golden path, the validator's checks and rubrics, and the scores of rejected runs" width="100%">
</p>

## Inside the plugin

<p align="center">
  <img src="docs/images/architecture.png" alt="Screen2Bench architecture: the orchestrator session, five skills, six agents, the clone project files, the hooks and the deterministic evidence gate" width="100%">
</p>

### Skills

| Skill | Role |
|---|---|
| `clone-from-videos` | Entry point and playbook: intake, rules, stage order, and lessons from earlier clones |
| `trace-recordings` | Frames and contact sheets from the videos; the action trace that drives the build |
| `build-environment` | The environment contract, seeded state and shared shell first, then screens in parallel; a starter app template |
| `write-tasks` | The task set: plans it from what the recordings show, sends one `task-builder` per recorded workflow and one `task-critic` over the set, and runs the task checks |
| `verify-benchmark` | The check scripts, the episode runner and the audit protocol |

### Agents

| Agent | Role |
|---|---|
| `builder` | Builds one unit (the state and shell, one video's inventory, the catalog, one screen group, or one fix) and commits only its own files |
| `critic` | Compares one group of rebuilt screens with their recordings and writes the list of differences; never edits the app |
| `task-builder` | Writes the tasks for one recorded workflow (goal, golden path, evals) and runs the task checks on them |
| `task-critic` | Reviews a task set it did not write, in the running clone, looking for wrong runs that pass and goals that give the answer away; never edits the tasks |
| `verifier` | Runs the check scripts on work it did not build and tries to disprove its claims |
| `auditor` | Labels why one agent episode scored what it did, with step-level evidence |

A seventh agent, `phi-reviewer`, reviews what ships for personal data without ever seeing the recordings (see
[Personal data](#personal-data)). Clones too large for one context run through two Claude Code workflows, `build`
and `check`, which run the reconstruction, task and verification work as parallel units in one shared checkout.

<details>
<summary><b>Hooks</b>: what holds a build to its stage order</summary>

<br>

The hooks act only inside a clone project (a folder with `clone/config.json`). Elsewhere they do nothing, apart
from `session_context.py` noting the build's start time (in a per-user cache) for a folder that holds recordings
but no clone yet, and
`agent_guard.py` refusing a bench-clone builder or workflow started with no clone in reach.

| Hook (event) | Role |
|---|---|
| `session_context.py` (session start, resume, clear, compaction) | Re-injects the playbook and the build's state: `clone/NOW.md`, and in a single-session build its work list and current stage |
| `guard.py` (before Bash, Monitor, ScheduleWakeup, CronCreate) | Blocks pattern kills, deletions, `git add -A`, AI attribution and foreground waits. Helper agents may run only read-only git |
| `read_guard.py` (before Read, Grep, Bash) | Refuses reading the plugin's own script source; the build runs the script instead |
| `look_guard.py` (before Write, Edit, MultiEdit, NotebookEdit) | Keeps recorded frames out of `app/`, holds the first app write for the survey of the recordings, and holds the lead's own app writes until the shell unit commits |
| `agent_guard.py` (before Agent, Task, Workflow) | Blocks builder spawns and workflows from the wrong folder or without the personal-data git hooks installed |
| `post_tool.py` (after a tool call or its failure) | Logs what the build has looked at (`clone/.hooks/looked.json`) and shows the scoreboard; never refuses |
| `stop_nudge.py` (end of turn) | In a single-session build, holds a stop while the scoreboard lists open gaps or no `State: DONE` line is written (a bounded number of times per commit), and holds DONE while a brand name or a RED privacy gate would ship. Elsewhere, asks once while `clone/NOW.md` lists open work |
| `subagent_stop.py` (end of a subagent's turn) | Holds a build or task unit that stops with its work unfinished while the run has room |
| `pre_compact.py` (before compaction) | Tells the compaction what the build must keep |

`build_hold.py`, `guides.py`, `holds.py`, `opening.py` and `worklist.py` are shared modules that these hooks
import. Holds release after a fixed number of refusals or at the run's finish clock, with two exceptions: the
privacy hold and the empty-task-set hold on `State: DONE` stay until the problem is fixed or the run nears its
stated limit.

</details>

<details>
<summary><b>Check scripts</b>: the deterministic gates</summary>

<br>

| Script | Checks |
|---|---|
| `check_env.py` | Determinism, reset, answer leaks, debug parameters, broken values, load budget; renders `/` first |
| `walk_golden.py` | Replays each task's golden path with real input. Empty, navigation-only and wrong-decision end states must not pass |
| `sweep_controls.py` | Clicks every visible control in every UI state, measured in painted pixels |
| `check_tasks.py`, `task_lint.py` | Task validity, and static lint against the task standard |
| `check_ui_text.py`, `fidelity.py` | Interface text against the recordings; each screen paired with its recorded frame (text recall, layout, SSIM, a side-by-side review sheet) |
| `milestones.py` | 2 to 20 model-free milestones per task, for episode progress summaries |
| `deid_scan.py`, `carry_over.py`, `brand_scan.py`, `served_scan.py`, `git_hooks.py` | Personal data, identifiers and brand names in everything that ships |
| `run_episode.py` | Runs one agent episode against the clone and writes its trajectory |
| `rank_check.py` | With the original app or a test instance of it: does the clone order agents the way the original does |
| `done_check.py`, `validation_report.py` | The done gate, and `clone/VALIDATION.md` (one row per check, with its newest log) |

The skills' `scripts/` folders also hold build-orchestration helpers: the scoreboard, fan-out briefs, status, scrub
and gates. Most scripts print their usage with `--help`; `served_scan.py` takes no arguments.

</details>

Usage details, every hook and the limits are also in [`bench-clone/README.md`](bench-clone/README.md).

## Personal data

Recordings of clinical software may show real people, so nothing the plugin ships may contain their data. "Ships"
covers every tracked file and the whole git history, the exported tree and the deployed site, and every screenshot
sent to an episode model.

Scripts enforce this. `deid_scan.py` checks the values the user lists, `carry_over.py` checks identifiers that the
recordings' OCR shows, `git_hooks.py` runs the same scan on every commit and fails closed, and `surrogates.py`
generates consistent replacement data in reserved formats. The `phi-reviewer` agent then reads only what ships,
never the recordings: a single-session build runs it once the fidelity review closes, and any other build should
run it before a first public release.

The scripts are a floor, not a guarantee: OCR misses handwriting, faces and barcodes, and quasi-identifiers need a
person. If a model reads recordings with real patient data, the user's organization needs an agreement that covers
it. The plugin does not make a deployment HIPAA-compliant.

## Tests

```bash
python3 -m pip install -r requirements-dev.txt
python3 -m playwright install chromium
python3 -m pytest -q tests
```

- **Coverage.** 168 test files cover the hooks, the check and release scripts, and the episode runner, with no
  network access or model calls.
- **Planted defects.** Integration tests serve a small fixture app with planted defects (`tests/fixtures/zoo`,
  catalogued in its `DEFECTS.md`). They check that the scripts go RED on each planted defect and GREEN on the clean
  app.
- **Two browsers.** The zoom tests run on the bundled Chromium and, when Google Chrome is installed, on Chrome too,
  because the two report CSS-zoom geometry differently.
- **CI.** `.github/workflows/ci.yml` runs the suite on Python 3.11 and 3.12, plus `claude plugin validate --strict`
  on the marketplace and the plugin.

<details>
<summary><b>Tests that need private data</b> (CI skips them)</summary>

<br>

- Some tests in 9 files run only when `BENCH_CLONE_ARCHIVE` points at a private archive of past builds.
- One test in `tests/test_brand_scan.py` runs only when `tests/data/brands_r3.txt`, a list of real names kept out of
  this repository, is present.
- One check in `tests/test_holds.py` runs only when `BENCH_CLONE_DRIVER` points at an external build driver.
- One regression test runs only when `BENCH_CLONE_RETRO_TRANSCRIPT` points at a private session transcript.

</details>

## Versions and provenance

- **Paper version.** The paper's builds ran a development tree frozen for its final round. 0.56.0 is the release
  with identical behaviour: apart from `plugin.json` and the README, every non-Python file is byte-identical, and
  every Python file is the same code apart from comments and docstrings (checked by comparing syntax trees with the
  frozen tree, which is not part of this repository). 0.56.1 and 0.56.2 change documentation and metadata only.
- **[CHANGELOG.md](CHANGELOG.md)** records every version and what it changed.
- **[PROVENANCE.md](PROVENANCE.md)** records which checks came from the development loop.

## Limits

- **Video shows only what happened.** Hover states, keyboard shortcuts and timing are not visible in a recording.
  The build decides them and lists each under *Open questions*.
- **Rubric evals need a harness.** The bundled scripts skip `llm_judge` evals. Score them with a harness that runs
  them, such as HealthAdminBench's.
- **Browser-only state needs a mirror.** Apps that keep state only in the browser need a small server mirror to
  serve the contract.
- **Fidelity is measured against the recordings.** `fidelity.py` compares the clone with the recordings, not with
  the original app. It warns; it does not gate. When it was introduced (0.6.0), its WARN named 22 of 25 held-out
  injected defects (renamed or removed labels, moved panels, removed controls), with 3 false alarms in 50 rerun
  pairs.
- **Ranking agents needs the original.** Whether a clone ranks agents like the original can only be checked against
  the original (`rank_check.py`); passing every internal check does not show it. Replaying nine models' stored
  episodes on two fax-portal builds that both passed the checks of the 0.6 era, one build kept 7 of 10 separated
  model pairs and the other separated none.

## Citation

If you use Screen2Bench, please cite the software ([CITATION.cff](CITATION.cff)). A paper citation will be added
once the paper is public.

```bibtex
@software{maheshwari2026screen2bench,
  author  = {Maheshwari, Yash},
  title   = {Screen2Bench (bench-clone): a Claude Code plugin that turns screen recordings of a web app
             into a benchmark environment for computer-use agents},
  version = {0.56.2},
  year    = {2026},
  url     = {https://github.com/som-shahlab/screen2bench}
}
```

## License

All rights reserved. Shared privately for research collaboration; see [LICENSE](LICENSE).
