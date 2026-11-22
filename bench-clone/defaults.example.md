# bench-clone defaults (example)

Copy to `~/.claude/bench-clone/defaults.md` and edit. Intake reads it first and pre-fills the recommended answer for each question; it still confirms mode, budget and personal data every time. Values the scripts need are copied into the clone's `clone/config.json`.

- **GitHub owner for the clone repo:** your-github-user
- **Deploy:** Vercel, public (anyone can open it without logging in)
- **Agent model:** a free OpenRouter model, e.g. `vendor/model:free`
- **Rubric model:** the same as the agent model
- **Spend cap:** $0 (free models only)
- **Workflow concurrency:** 8 units at once (the build and check workflows' `cap` arg); lower it when memory is tight
- **Agent view:** screenshot only, coordinate clicks (no accessibility tree)
- **Target harness:** the benchmark repo the tasks must load into, e.g. `org/benchmark-repo`
- **Machine limits:** start heavy jobs only under 70% memory; the full check runs alone
- **Check-in:** hourly
- **Status updates:** three lines: step and ETA, newest result, next
