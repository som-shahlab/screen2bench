---
name: build-environment
description: Build the cloned app for a bench-clone project - environment contract, seeded state and shared shell first, then screens and tasks in parallel. Use after the screen list exists, or when adding a screen or task to an existing clone.
---

# Build the environment

Scripts: `${CLAUDE_PLUGIN_ROOT}/skills/verify-benchmark/scripts/` (below: `$V`). References: `${CLAUDE_SKILL_DIR}/references/`. Agents can't expand these variables: put the absolute paths in their prompts.

**Healthcare software** (clinical or administrative): read `references/healthcare.md` before the first screen. Recordings may show real patients; nothing that ships may (replacement data via `scripts/surrogates.py`, documents regenerated, never cropped from frames).

Everything is built in parallel except the state and shell, which every screen depends on, and the golden drafts, which every screen prompt quotes (lane C, written while lane B runs). Each builder works in the shared checkout, owns only its unit's files (committed with `commit_units.sh`), and checks against its own server on its own port (clone-from-videos skill, Delegation).

## Before fan-out (you)

- `clone/trace/screens.md`, one line per recorded screen: `sNNN | /route | description`, e.g. `s004 | /orders/R2 | one order with its actions`. Routes are concrete URLs a seeded record makes valid.
- Copy every route into `routes` in `clone/config.json`. Commit on the default branch.

## Lane B: state and shell (one builder, first)

1. **Scaffold.** For a new app, copy the contents of `${CLAUDE_SKILL_DIR}/assets/app-template/` into the project root. For an existing app, add the four contract endpoints in its framework (`references/contract.md`) and give it the same one-file-per-screen layout.
2. **State for every screen at once**, in `data/seed.json`, which `seeded_state()` in `server.py` reads: every entity and field any frame shows, enough records for every route and task, and values that vary by seed. In port mode, every path an upstream eval queries must exist in `GET /__bench/state` in the upstream shape. Reset rebuilds all of it from the seed alone; time comes only from the contract clock.
3. **Shell:** header, navigation, layout, design tokens, font and page zoom in `app/index.html` and `app/app.css`, plus a stub `app/screens/<id>.js` per screen (title only) so every link already lands somewhere.
4. Done when `python3 $V/check_env.py --base-url <your server>` is GREEN. It is committed before any screen starts.

## Lane C: golden paths (drafted before the screens, alongside lane B)

Every recorded flow's golden steps are drafted by you, the lead, from the frames' labels in the `draft_tasks.py` drafts, before any screen prompt is written (`references/tasks.md`), since screen prompts quote the golden steps that touch each screen and a golden drafted after them is quoted in none. Screens are built to those labels. The drafts feed the work table of `clone/private/task_plan.md`; the tasks themselves are written by task-builders, one per plan entry (write-tasks skill), never by a screen builder. Once a step's screen is committed, its name is copied from the live page (`names.py`) and the task is shipped on `check_tasks.py --task <id> --ship` GREEN.

## Screens (after lane B)

Build screens used by the most golden paths first. One builder unit is one large screen, or several small screens (a few controls each, or sharing data) together; a small clone needs about 4 screen builders, since each agent costs a fixed start-up and a merge. Each prompt names: screen id(s), route, frames, trace lines, the golden steps on that screen, and the files the builder owns (`app/screens/<id>.js`, `.css`, `actions/<id>.py`). Rules in `references/screens.md`. The essentials:

- **Only what the recordings show.** No extra pages, fields, help text or hints. Every control cites a frame. Interface text no frame shows goes in `clone/UNRECORDED.md`, one line per string (first, or in backticks) with the user's answer; `check_ui_text.py` flags any string in neither.
- **Every control the recordings show enabled works** as far as the recordings and its control type's standard behaviour allow, with recorded data only (never invented records or people); every value a frame shows in a select, filter or tab set is an option. Disable only what a frame shows disabled (or the user says so), cited in `clone/disabled.json`. No stub message the original lacks.
- **Readable text is DOM text.** Targets are at least `min_target_px` screen pixels at the agent viewport and not covered.
- A screen that needs new state fields or a shell change reports it instead of editing `server.py` or the shell; you batch those into one change.

A builder is done when `check_env.py --route <route>` and `sweep_controls.py --route <route>` are GREEN, and `walk_golden.py --task <id>` is GREEN for each task whose golden path now has all its screens. `--changed` re-walks only touched tasks.

## Tasks

`references/tasks.md` has the format and the port and create rules. In create mode, tasks follow the write-tasks skill: the lead plans them in `clone/private/task_plan.md` and one bench-clone:task-builder writes each; a screen builder or verifier never writes a task. When a user is present, show them the task list (id, tier, goal, number of evals) while screens are built; in a solo build nobody answers, so never ask. A task that needs a screen no recording shows is not written.

## When a check is RED

The log names the route, control or task and the failing assertion. Fix the app, never the check, and never the task. If you believe a check is wrong, show a minimal case to the user before changing anything.
