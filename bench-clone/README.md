# bench-clone

The Claude Code plugin behind Screen2Bench. It turns 1 to 10 screen recordings of a web app into a benchmark
environment for computer-use agents:

- a clone of the app that can be reset to a seeded state and read as JSON (a four-endpoint HTTP contract);
- tasks with deterministic evals (HealthAdminBench's JSON shape), either ported from an existing benchmark or written
  from the recorded workflows;
- scripts that prove the clone is benchmarkable the way an agent experiences it (screenshots, coordinate clicks),
  plus an episode runner and an audit protocol.

## Install

The plugin works only when Claude Code has loaded it: a SKILL.md read by hand brings no hooks and no agents. The
repository root is its marketplace (`.claude-plugin/marketplace.json`):

```
claude plugin marketplace add som-shahlab/screen2bench
claude plugin install bench-clone@bench-clone
```

While the repository is private, `marketplace add` uses your git credentials (for example `gh auth login`). From a
local checkout, run `claude plugin marketplace add /path/to/checkout` instead.

**Check.** In a new session, `/bench-clone:clone-from-videos` must resolve and `bench-clone:builder` must appear among
the agent types. After editing the plugin, run `/reload-plugins` (or restart).

**Updating.** The installed copy is cached by version. A change reaches an installed plugin only after two things:
- the version is bumped in both `bench-clone/.claude-plugin/plugin.json` and `.claude-plugin/marketplace.json`
  (`tests/test_version_bump.py` fails until it is);
- you run `claude plugin update bench-clone@bench-clone`.

## Use

Start Claude Code **inside the folder that will hold the clone**. The hooks and builders all key off it.

```
/bench-clone:clone-from-videos ~/recordings/*.mp4
```

The skill reads its settings from the request (port or create tasks, the budget, whether real people appear in the
videos), decides what the request leaves open, and lists each assumption under *Open questions* in `STATUS.md`. It
then runs `quick_prepare.py`, which does the recording processing (intake, frames, surrogates, the template and the
brief), and leads the build, delegating to its agents: environment reconstruction and task generation (started
while the critics review the screens), then the close-out. A clone that fits one context (up to about 40 screens)
follows the single-session playbook (`scripts/stage.py` prints its stage). A larger clone runs through the `build`
and `check` workflows in `workflows/`; with a person present, that path may ask one batch of intake questions and
schedules an hourly check-in. Episodes are a separate step: `/bench-clone:verify-benchmark`.

| Skill | Does |
|---|---|
| `clone-from-videos` | Entry point: intake, rules, stage order, lessons from earlier clones |
| `trace-recordings` | Frames and contact sheets from the videos; an action trace with visible effects |
| `build-environment` | Contract, seeded state and shared shell, then screens; a starter app template |
| `write-tasks` | The task set: one `task-builder` per recorded workflow, one `task-critic` over the set, then the task checks |
| `verify-benchmark` | The check scripts, episode runner and audit protocol |

| Agent | Does |
|---|---|
| `builder` | Builds one unit (the state and shell, one screen group, or one fix); commits only its own files with `commit_units.sh` |
| `critic` | Fidelity review: writes how one group of screens differs from its recording; never edits the app |
| `task-builder` | Writes one recorded workflow's tasks (goal, golden path, evals), or repairs one task, and runs the task checks |
| `task-critic` | Adversarial review of a task set it did not write, run in the clone the way a tested agent would; never edits the tasks |
| `verifier` | Checks work it did not build: runs the verify scripts, compares a screen with its recording, tries to disprove a claim |
| `auditor` | Labels one agent episode with step-level proof (screenshot, the model's own words, click replay) |
| `phi-reviewer` | A blind review of what a release ships (the export, its history, the running clone; never the recordings) for identifiers the scripts cannot see. A single-session build runs it once the fidelity review closes; any other build should run it before a first public release |

The hooks act only inside a clone project (a folder with `clone/config.json`). Elsewhere they do nothing, apart from
`session_context.py` noting the build's start time (in a per-user cache) for a folder that holds recordings but no
clone yet. There is
one exception: `agent_guard.py` refuses a bench-clone builder spawn, or a Workflow that names bench-clone, when no
clone is at or above the working or start folder. Such agents therefore never work in the wrong folder.

| Hook | Does |
|---|---|
| `guard.py` (before Bash, Monitor, ScheduleWakeup and CronCreate) | Blocks pattern kills, deletions, `git add -A`, AI attribution and foreground waits (long `sleep`, polling loops); those run in the background instead. Helper agents get git default-deny: only `status`, `diff`, `log`, `show`, `rev-parse`, `ls-files`, `grep` and `blame` pass, also behind `env`, `command`, `nice` or `timeout`; any git inside `sh -c`, `bash -c`, `eval`, `xargs` or an interpreter's string is refused. Helpers share one checkout and commit only through `commit_units.sh` |
| `agent_guard.py` (before Agent, Task and Workflow) | Blocks a builder spawn or a bench-clone workflow when there is no clone at or above the working or start folder, or when the clone's personal-data git hooks are not installed |
| `read_guard.py` (before Read, Grep and Bash) | Refuses reading the plugin's own `.py`, `.js`, `.mjs` and `.sh` source; run the script instead (most print their usage with `--help`). Reference `.md` files stay readable |
| `look_guard.py` (before Write, Edit, MultiEdit and NotebookEdit) | Keeps recorded frames and tiles out of `app/`, holds the first app write for the survey (the timeline and type sheets, one full-size frame per workflow type; a bounded hold), and holds the lead's own app writes until the shell unit commits |
| `post_tool.py` (after a tool call, or its failure) | Logs what the build has looked at in `clone/.hooks/looked.json`, shows the scoreboard after an app commit, and brings the tasks guide in early; never refuses |
| `pre_compact.py` (before compaction) | Tells the compaction what the build must still know afterwards: files written, checks run, the work list |
| `session_context.py` (session start, resume, `/clear`, after compaction) | Re-shows the skill's playbook and NOW.md's state, status and next items; a single-session build also gets its work list, current stage, layout notes and screen ledger |
| `stop_nudge.py` (end of turn) | In a single-session build: holds a stop while the scoreboard lists open gaps or no `State: DONE` line is written (a bounded number of times per commit), holds DONE while a brand name or a RED privacy gate would ship, and gives the close-out once. In other clones: if NOW.md still lists next items that are not waiting on a background job, asks once whether one can be done now; the second stop goes through |
| `subagent_stop.py` (end of a subagent's turn) | Holds a fan-out build or task unit that stops with its work unfinished while the run has room, a bounded number of times per unit |

`build_hold.py`, `guides.py`, `holds.py`, `opening.py` and `worklist.py` are modules shared by the hooks. `guides.py`
holds the task standard, which `write-tasks`, both task agents and the stage-3 reference quote word for word.

## Requirements

Python 3.11+ and `ffmpeg` on PATH (on Linux also `/usr/share/dict/words`, for example the `wamerican` package). The
workflow tests need Node.js and skip without it. The personal-data scans need an OCR engine, Apple Vision (through
`pyobjc-framework-Vision`, on macOS) or the `tesseract` binary, and report RED without one; PDF scanning also needs
poppler's `pdftotext` and `pdftoppm`. From a checkout of the repository, run
`pip install -r requirements-dev.txt && playwright install chromium`. Episodes need an OpenAI-compatible endpoint
(OpenRouter by default, `OPENROUTER_API_KEY`).

## Limits

- Traces are inferred from video. Hover states, shortcuts and timing aren't visible; the build decides them and lists each under *Open questions*.
- `llm_judge` evals are skipped by the bundled scripts. Score them with a harness that runs rubrics through a model.
- Apps that keep state only in the browser need a small server mirror to serve the contract.
- `fidelity.py` measures the clone against the recordings, not the original app, and warns rather than gates. The
  `critic` agents review appearance screen by screen.
- Whether a clone ranks agents like the original can only be checked against the original (`rank_check.py`).
  The root README gives the measured numbers for both.
