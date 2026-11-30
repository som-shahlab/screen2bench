Interactive sessions only: a solo (headless) build skips this.

# Not wasting wall time (never at the cost of the clone)

Measured on one long interactive clone build:
- the lead sat stopped, waiting on notifications, for 56% of that time;
- agents averaged 2.0 running against a cap of 5, with none running 25% of the time;
- there were about 29 full checks of 25–61 minutes each before they were sharded, and 11.5 minutes after;
- 185 fix jobs went through roughly 60 rounds of find, fix, full check, release.

None of that was slow typing. It came from waiting, and from doing things one at a time.

## Before and after

| Situation | What happened | Do this instead |
|---|---|---|
| A 1–2 px CSS fix | The fix job ran the baseline suite, its own tests and the golden walks: 18–40 min (33 min for one fix) | Grep the tests for every selector and value you changed and run those (20–60 s). Commit. The background check covers the rest. |
| Releasing | Started a full check at release time, waited 25–61 min, then restarted it when HEAD moved | Ship the newest commit whose background check is GREEN with `release_chain.sh` in the background. Don't wait for it. |
| Overnight fidelity pass | One audit at a time: 5 releases and 7 full checks in 6 h | One blind audit of the whole build (about 20 min), then group the findings by file, run up to the cap of fix jobs, one check and one release |
| "The platform is slow" | 61 foreground test runs chasing it | Take one browser performance trace first. It showed our own test-id tagger was 10.5 of 11.9 s. |
| Three agents busy, so the cap is full | Ended the turn "waiting on X"; a 22-min gap | Do the next item in NOW.md yourself: read a committed job's report, audit a finished episode, write the next brief, run a targeted test |
| An agent has reported | Left it idle: one sat for 107 min holding a slot, 1,063 agent-minutes in total | Stop it (TaskStop) in the same turn you read its report |
| API outage | 90 min idle until the hourly check-in fired | When work stops for an outside reason, note it in NOW.md and retry on the next check-in; meanwhile do local work |
| Fitting into the target harness | Found out on day 1 afternoon that 0 of 35 tasks loaded | Load task #1 through the harness in hour 1, before writing more tasks |

## Rules

- **Checks run in the background, on every commit.**
  - Start `ci_watch.sh` at step 2; it idles until a task has evals and a golden path, and starts runs at least 10 min apart. It runs every check on a `git archive` tree of each new default-branch commit, sharded (pytest `-n`, sweeps and golden walks spread over several servers), and caches the result per commit. Commits that touch only `*.md` reuse the last result.
  - Ship any commit whose cached result is GREEN.
- **Fix jobs never run a base suite.**
  - The base result is the cached one. A job runs its new test plus the test files that touch its files, then commits.
  - Before the job commits, grep the app for every selector the job changed and the tests for every value it moved, and run every hit. Changes to shared chrome get the full check on the merged commit.
- **Move on as soon as a job's commit exists.** Don't wait for an agent's optional extra checks.
- **Heavy jobs one at a time.**
  - The full check, a sweep over every route and the screenshot regression pack each load the machine; run one at a time. The full check always runs alone.
  - Light work (reading logs, a targeted test, writing briefs) goes beside them. Two heavy jobs at once made 8 tests time out that all passed alone.
- **Never wait in the foreground.**
  - Start long commands (reach, the full quick_check, validate) with `run_in_background` and keep building; their results arrive as notifications. A solo build never waits on one (the hooks refuse foreground waits); only the close-out at FINISH NOW runs its gates in the foreground.
  - In that run, 706 status polls and 127 foreground sleeps added up to hours.
- **Find every error in one pass.**
  - Coverage comes from one full audit per build: one validator compares every screen with its keyframes and returns all findings grouped by the file a fix would touch. (One audit agent per video costs more and finds no more on recorded items.) One builder then takes each file's batch, not one finding at a time.
- **Profile before calling something flaky.** A "load flake" that lasted days was our own code.
- **Re-plan when the ETA slips,** not when the user asks. Write what's left and the critical path in NOW.md, then parallelize; never cut a screen to meet an ETA.
