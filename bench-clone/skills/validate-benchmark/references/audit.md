# Episode audit

Goal: decide **why** one episode got its score, with proof a stranger can check. Audits that skip the replay blame the model for environment bugs.

## Inputs

- `clone/runs/<episode>/trajectory.json`: task, model, per-step action, the model's own words (`thought`, `raw`), errors, final state, per-eval results.
- `clone/runs/<episode>/shots/NNN.png`: the screenshot the model saw before each step.
- `clone/tasks/<task>.json`: goal and evals.
- Replay: `python3 <scripts>/run_episode.py --replay clone/runs/<episode> --step N` (`<scripts>` is the validate-benchmark scripts folder given in your prompt) re-executes the recorded actions on a fresh reset and reports, for each click, what element was hit and whether the screen changed.

## Procedure

1. Read the goal, the eval results and the step list.
2. Find the **divergence step**: the first step after which the outcome could no longer be right.
   If the task has milestones, start from the first milestone the episode missed (`milestones.py report RUN_DIR`):
   the divergence is between the step that reached the previous milestone and the end. The report only narrows the
   search; it is not proof.
3. Look at that step's screenshot and quote the model's own words for it.
4. If the step is a click, run the replay for it. Verdicts: `hit-and-responded`, `hit-no-response`, `covered`, `missed-target`, `not-interactive`.
5. Pick exactly one label and write `clone/runs/<episode>/verdict.md`.

## Labels

| Label | Use when (proof required) |
|---|---|
| `pass/clean` | Score 1 by a legitimate path |
| `pass/suspect` | Scored via a shortcut, an answer visible on screen or in a hint, or an eval that credits arrival. This is an environment defect. |
| `env/dead-control` | Replay: the right control was hit and nothing happened |
| `env/covered` | Replay: the click hit an overlay |
| `env/missing-screen` | The task needs a screen or control the clone lacks |
| `env/state` | The screen showed the right result but state didn't record it |
| `eval/false-negative` | The model did the task; the eval says no (quote the eval and the state value) |
| `eval/false-positive` | The eval passed without the task being done |
| `agent/navigation` | Never reached the needed screen though a click path existed (cite it) |
| `agent/misread` | Read a wrong value (cite the screenshot and its words) |
| `agent/form` | Wrong or missing field value |
| `agent/loop` | Same action 3+ times with no change |
| `agent/false-done` | Declared done with requirements unmet |
| `infra/*` | API errors, empty or truncated model output, timeouts, harness crash (quote the error) |

**Never label `agent/*` for a failed click until the replay says the click hit the intended control and the app responded.** An `empty_output` event with `finish_reason: length` in the trajectory's `events` is truncated reasoning (`infra/truncated`), not a model mistake: re-run with a larger `--max-tokens`.

**Partial scores** (between 0 and 1): label the divergence of the first failed eval, and list the other failed evals under PROOF.

## verdict.md

```
EPISODE: <id>  TASK: <task>  SCORE: <x>  LABEL: <label>
DIVERGENCE STEP: <n>
PROOF:
  - shots/<file>: <what is visible>
  - model said: "<verbatim excerpt>"
  - replay: <verdict, element hit, screen changed yes/no>
  - eval <i>: expected <v>, got <v>
NEW DEFECT: <one line, or none>
COULD NOT CHECK: <list>
```

## Second opinions

| What | Which episodes | How |
|---|---|---|
| Blind re-audit | every `pass` above its baseline (every `pass` in create mode), every `env/*` and `eval/*`, and 1 in 10 of the rest | A second auditor, not shown the first verdict, labels it again. Disagreements go to a third auditor given both verdicts. |
| Eval check | 1 in 10 failed episodes (at least 5) | From state and screenshots, decide whether the model actually achieved each failed eval. |

If more than 5% of checked evals were actually achieved, stop before reporting any score: for created tasks, fix the evals; for ported tasks, the fix belongs in the clone's state (evals stay byte-identical), or tell the user.
