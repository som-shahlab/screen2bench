Interactive sessions only: a solo (headless) build skips this.

# Workflow path (quick_prepare.py printed FITS no)

Large clones go to two plugin workflows; you coordinate (about 15-25 calls): intake, start prep, launch `build`, launch `check`, write the contract and report, run the done gate, release. Don't read the plugin's reference files yourself: every unit brief names the one reference that unit needs. `$N` = this skill's `scripts/`.

## Steps

| # | Step | You do | Done when |
|---|---|---|---|
| 1 | **Intake** (~2 min, never ask) | Save the user's request verbatim to `clone/private/request.txt`, then `python3 $N/prompt_intake.py clone/private/request.txt --project .`: it reads every answer from the request (mode, task source, real people, episodes, release, viewport, ports, concurrency from "at most N agents", the contract and status files) and lists what it had to assume. If the request says no human is present, never ask anything: take its conservative defaults and write each assumption under *Open questions* in the status file. Otherwise ask in ONE batch only about `assumed` fields. Run `intake.py` with those answers (`--help` lists its flags): config, the never-ship `.gitignore` (frames, raw, evidence, `clone/private/`, `clone/NOW.md`, `clone/notes/`), personal-data git hooks, first commit. Then `prompt_intake.py ... --config clone/config.json` records every answer intake.py did not, and `python3 $N/status.py <project>` creates NOW.md. | config committed; hooks GREEN |
| 2 | **Prep** (background, $0) | Run the exact prep command `next.py` prints (`prep.sh --recordings <dir> --clone <project>/clone`) with `run_in_background`. It writes frames, OCR, per-screen packets under `clone/private/packets/<screen-id>/` and the personal-data draft `clone/private/pd_draft.txt`. When it lands, copy the draft to the personal-data file (`cp clone/private/pd_draft.txt clone/personal_data.txt`, config `personal_data_file`, git-ignored; commits are refused while it is empty), read it once, delete lines that are interface words (a field label, a menu item), add any name or ID the recordings show that it missed (never quote values in chat or in any committed file); then `python3 ${CLAUDE_PLUGIN_ROOT}/skills/build-environment/scripts/surrogates.py map`. | packets and the surrogate map exist |
| 3 | **Build** | First `python3 $N/scaffold.py <project>` (template, replay tools, contract file, `build_mode`), commit what it lists. **`build_mode` solo: run `stage.py` instead (SKILL.md)** and skip the two workflows. Otherwise: `python3 $N/next.py <project> --workflow-args > clone/private/run_args.json`, then the Workflow tool: `{"name": "bench-clone:build", "args": <that file's JSON, as an object>}`. Concurrency is `args.cap`: the request's "at most N agents", else 8 (lower it if memory used is above ~70%). Ports come from the request's allowed range. While it runs, do nothing that touches the project's files. | the result lists no `failed` units |
| 4 | **Check** | Workflow `{"name": "bench-clone:check", "args": <clone/private/run_args.json>}`: privacy gate, the full background check and one blind audit on HEAD, fix units grouped by file, then a final re-check. | result `gate: GREEN` (solo: `clone/evidence/ci/<HEAD>.txt` GREEN, or each RED but the review's listed UNVERIFIED) |
| 5 | **Contract + report** | `scaffold.py` already put `walk_golden.py` and its modules in `tools/` and wrote the contract file over `tools/contract.py`; check it fits the request's format (below) or write it (config `contract_file`, default `CONTRACT.json` at the project root; format below) and `clone/REPORT.md` (headings: Link, Pages and features, Tasks and scores, Intended quirks, Unintended quirks, Walkthrough). Self-test the contract: `start` on a free port, `reset`, `eval` (one line per task), `golden` for every task (exit 0), `eval` again. Commit. | every task's `golden` exits 0 and `eval` prints PASS after it |
| 6 | **Done** | With a release (config `release` not false): `python3 $V/done_check.py`, a `bench-clone:phi-reviewer` on the export when real people are recorded, the user's go, then `bash $V/release_chain.sh` in the background. Then, and only after the check workflow's GREEN and the contract self-test, write the line `State: DONE` in the status file (config `status_file`, default `STATUS.md` at the project root, committed, with *Open questions*; no identifiers in it) and stop. NOW.md stays internal and git-ignored. | `python3 $N/next.py` prints `STEP: DONE` |

After each workflow result: run `python3 $N/status.py <project>`, add the result's `questions` to NOW.md *Open questions*, and, if a human is present, give the three-line status (below). **Resume** (a workflow returned `failed` units, was stopped, or the session restarted): re-read `clone/private/run_args.json` and call Workflow with the same `name`, those SAME `args` and `resumeFromRunId`. Never resume without `args`: the workflow stops at once with `args missing ...`. A unit counts as done only if its commit exists; files a crashed unit left without a commit are redone.

### Contract file

```json
{"start":  "python3 server.py --port",
 "reset":  "python3 tools/contract.py reset",
 "golden": "python3 tools/contract.py golden",
 "eval":   "python3 tools/contract.py eval"}
```
Run from the project root, arguments appended: `start <port>`, `reset <base_url>`, `golden <task_id> <base_url>` (resets, replays, exits 0 only if the path completes), `eval <base_url>` (one `<task_id> PASS|FAIL` line per task on the current state). `tools/contract.py` comes from the app template (scaffold.py). If the request names other keys or a different format, follow the request.

## When workflows are unavailable

(Pro without Dynamic workflows in `/config`, or an organization that disabled them.) Same units, run by you: `python3 $N/next.py <project>` prints the step, the ready units and what blocks the rest (≤15 lines). Start each ready unit as a background `bench-clone:builder` agent (verifier for `verify-*` units) with no `isolation`, using the brief from `workflows/build.js` for that unit kind (one port per agent from 3101 up, its owned files, its one reference, the commit command). Up to the concurrency cap at once. On each completion notification, run next.py again and start what became ready. Never wait for a whole wave.

## Delegation rules (both paths)

- One unit = one agent, its own files and its own port. Units share the checkout: no worktrees, no branches, no merges.
- The agent that built something never verifies it: evals and audits are `bench-clone:verifier` units.
- Each brief names the project dir, the unit id, the files it owns, what to read, its one reference, its port, the check, and the commit command `bash <commit_units.sh> <unit-id> <owned paths...>`.
- Unit reports go to `clone/notes/reports/<unit>.md` (git-ignored); agents return only small schema JSON.

## Check-in

Only when a human is present: at intake, `CronCreate` a recurring hourly check-in (a minute that isn't :00 or :30) with the prompt `bench-clone check-in: run python3 <abs $N>/next.py <project> and act on its NEXT line`. Tell the user once that it lasts only for this session and fires only while the session is idle. Delete it at DONE or when the user says stop.

## When the user says stop

When the user says stop: set `State: PAUSED` in NOW.md, stop running workflows (`/workflows`, x) and your own background jobs by their PID files, delete the check-in, and give the status update with what is left.

## Status updates to the user

Three lines: (1) step, ETA, money spent; (2) the newest `RESULT` line with its log path; (3) next actions and anything blocked on the user. If blocked on the user, ask once, then keep working on everything the answer doesn't block.
