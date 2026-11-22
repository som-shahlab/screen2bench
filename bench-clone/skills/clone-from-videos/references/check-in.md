Interactive sessions only: a solo (headless) build skips this.

# Check-in

The check-in cron sends this file's path; read it, not the whole skill. The *Always* rules are already in context (the session-start card re-shows them after compaction).

1. Read `clone/NOW.md`.
2. Read every committed job's report, audit finished episodes, and stop (TaskStop) every agent whose report you have read. If an agent slot is free, start the top *Next* item.
3. Reopen any ticked item whose own evidence says "no change", "still open" or "not confirmed".
4. If the ETA slipped, re-plan in NOW.md: what is left, the critical path, what to cut.
5. Update NOW.md. Start an item that only waits on a background job with `waiting:`; the stop hook does not hold the turn open for it.
6. Give the three-line status update: step, ETA, money spent; the newest `RESULT` line with its log path, plus episodes run and audited; the next actions and anything blocked on the user.
