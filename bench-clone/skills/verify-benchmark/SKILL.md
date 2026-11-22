---
name: verify-benchmark
description: Prove a bench-clone environment is benchmarkable - run the deterministic checks (determinism, golden paths, every control in every state, personal-data scan), then run and audit agent episodes. Use before claiming a clone works, is done, or before reporting any score.
---

# Verify the benchmark

Scripts find bugs; episodes measure models; audits decide whether a score is real. Don't swap these roles.

All scripts are in `${CLAUDE_SKILL_DIR}/scripts/`. Run them from the project directory (they find `clone/config.json` by walking up); pass `--base-url` to test another server. Each prints `RESULT: GREEN|RED|ERROR`, writes its full log to `clone/evidence/`, and exits 0, 1 or 2. Check details and fixes are in `${CLAUDE_SKILL_DIR}/references/checks.md`. Optional tools (milestones, validation_report, rank_check, fidpack, fidbisect): `references/optional-tools.md`, read only when you use one.

## 1. Checks (minutes, no model calls)

Run them on a committed tree, against a server started from that commit. Each script resets the server it targets, so never run two checks against one server: give each its own server on its own port and pass `--base-url`.

| Script | Proves |
|---|---|
| `check_env.py` | Reset is deterministic and complete; no wall-clock or unseeded randomness in source; debug parameters are inert; no broken values (NaN, undefined, Invalid Date), console errors, overflow or duplicate ids on any route |
| `walk_golden.py` | Every task's golden path works by coordinate clicks from its start page and passes all evals; doing nothing scores 0; only navigating doesn't pass; a partial or wrong final state doesn't score 1.0; the path fits in 80% of the step cap |
| `sweep_controls.py` | Every visible control, on every route and in every state (clean, inside each dialog or menu, after Back), does something visible, isn't an unrecorded stub, empty panel or uncited disabled control, isn't covered, and is big enough. `--task-start ID` and `--seed N` sweep the states agents actually start in |
| `names.py` | Lists the names a golden step can use on a live page (`--route`, or `--task ID --upto N` after the task's first N steps), as the replay and the agents' harness find them, and whether the golden walker resolves each; golden step names are copied from it |
| `check_tasks.py` | Each task can only be solved by doing it: it replays each task's golden, its wrong runs and its correct runs (`clone/counterexamples/`, `expect` fail or pass: each must end the way it says); no task's evals give full credit on another task's golden final state; and every value an eval compares that a golden step types or selects is in the goal or on a screen shown before that step (WARN), so an agent can know it. `--task <id> --ship` ships one task; the full run on HEAD is the DONE task check |
| `check_ui_text.py` | Interface text comes from the recordings: every button, tab, column, heading and label string (data masked) appears in some recording frame's OCR or in `clone/UNRECORDED.md` (WARN); select, filter and tab values too. Needs the local `clone/frames/`, not CI |
| `fidelity.py` | How closely the clone matches the recordings, frame by frame: each recording-anchored golden step and each `screens.md` route is paired with its recorded frame (side-by-side PNGs + `REVIEW.md` worst-first with the missing interface words) and scored for text recall/precision, layout offset and SSIM; plus screen, control and trace-anchor coverage. WARN only (recall < 0.8 or coverage < 1); needs local `clone/frames/` |
| `deid_scan.py` | No term from the personal-data file appears anywhere in the project, case-insensitively. Also run it with `--git-diff <base>` before each commit and `--url <demo>` after each deploy. |
| `carry_over.py` | No identifier-shaped value (phone, SSN, email, full date, ZIP, ID of 6+ digits, street address) and no person or organisation name that a recording frame shows (beside a label or a person word, as a seed-data name, or ending in Hospital/Clinic/Inc...) appears in anything that ships (files, file paths, image text, the whole git history), so data nobody listed in the personal-data file is caught too; values are never echoed. Public values that identify nobody go in `clone/carry_over_allow.txt` with a `# reason`. Needs the local `clone/frames/` OCR, like `check_ui_text.py` |
| `git_hooks.py install` / `check` | pre-commit and commit-msg hooks run `deid_scan.py` on the staged files and the message, inside git, so a commit with a listed term is refused whoever makes it; fail closed if the scanner moved. Install at intake when `personal_data_file` is not `none`. |
| `bench-clone:phi-reviewer` (agent) | Healthcare releases: a blind reviewer that reads only the export, its history and the running clone (never the recordings) and reports quasi-identifiers, free text, images, documents and licensed code text the scripts cannot see. Run before the first public release and after any change to seed data, documents or images; its report goes to the user with `fidelity.py`'s REVIEW.md for sign-off. |

**At scale, shard:** `verify_sharded.sh` runs every check on one commit across several servers: routes are split into one group per port and swept in parallel, alongside `check_env.py` and `walk_golden.py` on servers of their own. `ci_watch.sh` runs it in the background on each new commit (see `references/checks.md`). The sweep costs about 0.4–1 s per control per state, and wall time is set by the largest group.

The clone is ready for episodes only when every check (pytest when `tests/` exists, plus the six scripts; `verify_sharded.sh` runs all but `check_ui_text.py`) is GREEN on the same commit. Quote the `RESULT` line of `clone/evidence/ci/<sha>.txt` when you report.

**If you add your own check, watch it fail first:** plant the defect it should catch, confirm RED, remove it, confirm GREEN.

## 2. Episodes

```
python3 ${CLAUDE_SKILL_DIR}/scripts/run_episode.py <task> --model <slug> --arm <arm> [--rep N] [--max-tokens N]
```

- Real models run only on a checked commit: `run_episode.py` refuses unless `clone/evidence/ci/<HEAD sha>.txt` starts with `RESULT: GREEN`. `--allow-unverified` overrides and marks the run `[UNVERIFIED build]`; such runs are never reported as scores. `scripted:*` models are not gated.
- One episode per call; the trajectory and screenshots go to `clone/runs/<task>__<arm>__<rep>/`. Episodes also reset their server: concurrent episodes each need their own server.
- An **arm** is one model + settings combination. Give each a unique name, e.g. `clone-<model>-<mode>`, and never reuse it.
- The model is called through an OpenAI-compatible API: base URL from `OPENAI_BASE_URL` (default `https://openrouter.ai/api/v1`), API key from `OPENROUTER_API_KEY`.
- `usage` in the trajectory has tokens and `cost_usd` (the billed cost OpenRouter reports; 0 from providers that don't report it, so price those from their per-token rates).
- If a reply is empty because it ran out of tokens, the runner retries once with double `--max-tokens` and records a `truncated_reasoning` event. For parity runs, set `--max-tokens` to the baseline's and count any episode with that event as `infra/truncated`.
- To use another harness instead, point it at `base_url` and the tasks, and block `/__bench/*` from the agent (it would expose state and reset). The same audit rules apply.

1. **Harness check first, free:** `run_episode.py <task> --model scripted:golden --arm check` must score 1.0 and `--model scripted:noop --arm check` must score 0. These are not counted or audited.
2. **One real episode** on a free or cheap model. Confirm from the screenshots that the model sees the app, and note `usage.cost_usd`.
3. **Smoke:** one task per tier plus the riskiest, 5–10 episodes, 1–3 at a time. Audit every one before running more.
4. **Larger runs:** propose to the user first: "N tasks × R reps = E episodes, about T hours, about $C measured on the smoke run, to answer: ___". Price from the smoke episodes of the same tasks, not an average. Never exceed `budget_usd`; with 0, free models only.
5. **After a fix,** re-run only the affected tasks, but report only numbers from a single build (below).
6. **Episodes without a score** (`infra/*`) get exactly one rerun at identical settings. Decide this before the run and apply it to every arm.

Free models have daily caps and shared rate limits: after an HTTP 429, wait before the next episode instead of retrying immediately.

## 3. Audits

One `bench-clone:auditor` agent per finished episode, protocol in `${CLAUDE_SKILL_DIR}/references/audit.md`. Audit as episodes finish, not at the end. Every `env/*` or `eval/*` label is a defect: fix it at its source, add a check that would have caught it, and re-run only the affected tasks.

## 4. Compare with the original (when one is available)

If the user has the original app, compare model rankings on both (`rank_check.py`; protocol in `references/optional-tools.md`) and report the result, or say there was no original to compare with.

## Reporting results

- Only numbers printed by the scripts or computed from `clone/runs/*/trajectory.json`, with the path.
- One build per table: every episode in it has the same `health_sha`. After a fix, re-run every task you report, or report the builds separately.
- Per task: mean score, n, and how many were audited clean. With 1–3 runs per task these are descriptive only.
- For a port, the pooled difference against the baseline uses a paired bootstrap over tasks (resample tasks, 95% interval). An interval that includes 0 is "not shown", never "equal". Name the harness, the scoring setup (with or without `llm_judge` rubrics) and every deviation (build-environment `references/tasks.md`, Port mode).
- Every attempt is listed, including `infra/*` episodes and their reruns.
- Any task scoring above its baseline is investigated before anything is reported.
