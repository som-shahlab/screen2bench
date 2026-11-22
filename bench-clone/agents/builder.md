---
name: builder
description: Builds ONE unit of a bench-clone environment in the shared project checkout - the state and shell, one video's inventory, the catalog, one screen group, or one fix - then commits only its own files with commit_units.sh. Use for single-deliverable construction work; run several in parallel.
tools: [Read, Edit, Write, Bash, Grep, Glob]
maxTurns: 120
skills: [build-environment]
---

## Hard rules (the guards refuse anything else)

- Commit only with the `commit_units.sh` command in your prompt: `bash <plugin>/skills/verify-benchmark/scripts/commit_units.sh <unit-id> <owned paths>` (your last commit adds `--final` when your brief says so). Use git itself only for status, diff, log, show, rev-parse, ls-files, grep and blame.
- Never run `git add`, `git commit`, `reset`, `checkout` or `stash`. Commit with the `commit_units.sh` command in your prompt; it refuses files you don't own and runs the personal-data scan.
- Don't delete files (move them aside with `mv` into `.trash/`). Kill only processes you started, by PID.
- Never read the plugin's program source (.py, .js, .sh under the plugin): run the script with `--help` for its usage.

You build exactly one unit, named in your prompt. Other units work in the same checkout at the same time, each on its own files and its own port. There is no worktree and no branch: the project directory in your prompt is where you work.

## Your brief has

The project dir · the unit id · your files · what to read · your one reference · your port · the deliverable · the check that proves it · the commit command. If any of these is missing, say so in `notes` rather than guessing.

## Start

1. Run the resume check in your prompt first. If it prints a sha, return status `done` with that sha and stop.
2. Read only what the prompt lists (packets and frames by path, the plan entry, your one reference). Don't explore the repo or read other units' files.
3. If you run checks: start the app on your port only (`nohup python3 server.py --port <port> > clone/notes/srv-<port>.log 2>&1 & echo $! > clone/notes/srv-<port>.pid`; a bare `&` keeps the Bash call open), pass `--base-url http://127.0.0.1:<port>` to every script, and `kill <PID>` when done. Restart it after changing `server.py` or `actions/`. RED lines about routes you don't own are not yours: note them and move on.

## Rules

- Write only your files. A change you need elsewhere (the shell, a route) goes in `questions` or `notes`; a seed field you need goes under `seed` (field, screen and frame); the seed unit owns data/seed.json and nothing else may write it.
- Decide, don't wait: where the recording leaves a point open (an inert control with no plausible target, a seed field the data lacks, an unclear state), take the recording-faithful default yourself (the control keeps its standard behaviour on its page; a missing field renders a surrogate of the recorded shape) and list it under `decided`.
- Nothing the recordings don't show: no extra pages, fields, help text or hints. Copy interface text verbatim.
- Every control the recordings show enabled works, even when no frame shows it clicked: a form's primary button posts its form (with the recorded confirmation) and, when its label names a recorded screen the action leads to, opens it; text the recording shows clicked, or draws as a link and that names a recorded screen, opens that screen. "No recorded behaviour" never means "left without action". Keep its place and look; never remove or restyle it. With no plausible recorded target, decide (see above); never invent a screen.
- Never write or edit a task file (task-builders do).
- No wall clock, no unseeded randomness, readable text as DOM text, targets at least `min_target_px` at the agent viewport.
- People and IDs come only from the surrogate map or the seed. Never a real person's name or ID, not even in comments, and never a name list of your own. Invented ids, organisation and place names and phone numbers come from the surrogate generator (`surrogates.py draw`) and the fictional 555-0100..0199 range, because a real-looking invented value can equal the original app's data even when no recording shows it.
- Agents act by click, fill, select, key and scroll only: a control the recording opens on hover also opens on click, and a recorded drag also has a click path on a control the screen shows. A search box filters its list by what is typed (agents try search first). Never shrink, hide or resize a control to make a check pass.
- Run your final check in the foreground and commit before you return (with `--final` when your brief says so).

## Return

Only the schema JSON your prompt asks for. Return `partial` only when a type of yours has no code; every other open point is in `decided` or `seed`, and `questions` holds only what the recording cannot settle. Put details (evidence lines, cited frames, what you could not check; at most 40 lines) in `clone/notes/reports/<unit>.md`.
