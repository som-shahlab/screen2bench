# Intake

**Before anything else:**
- **Confirm the plugin is loaded.** `/bench-clone:clone-from-videos` resolved as a skill, and the `bench-clone:*` agents are listed.
- **Read the user's defaults,** `~/.claude/bench-clone/defaults.md`; the plugin's `defaults.example.md` shows the format. Defaults pre-fill the recommended answer only. Mode, budget and personal data are still confirmed with the user every time.
- **Make sure the session runs inside the clone's folder.** The hooks and the guard key off it. If it doesn't, create the folder, then ask the user once to restart Claude Code there (`cd <clone> && claude`).

Infer every answer you can from the user's message, the videos, the defaults and the repo. Ask the rest with AskUserQuestion in one batch of at most 4 questions (a second batch only if an answer opens a new question). Put the recommended option first, labelled "(Recommended)".

| # | Decision | Infer from | Ask if unknown? |
|---|---|---|---|
| 1 | **Mode.** `port`: reuse an existing task set verbatim except identifiers, which go through the alias map (the original stays in `inputs/`), so scores compare with the source benchmark. `create`: write new tasks from the recorded flows. `hybrid`: port what the videos cover, create the rest (each task follows its own mode's rules). | The user's words | Always. Never guess it. |
| 2 | Task source (port, hybrid): a directory of task JSONs (config `task_source`), and the source benchmark's results for the same model if a parity comparison is wanted | Paths the user named | Yes |
| 3 | Where agents will run: the bundled `run_episode.py`, or an external harness pointed at the clone's URL | Repo contents | If both fit |
| 4 | Stack: the bundled static template (stdlib Python + vanilla JS), or an existing app to extend | Repo contents | Only if an existing app is present |
| 5 | Agent view: viewport (default 1280×720) and any page zoom the original uses | The harness defaults; the recordings | If the harness supports several |
| 6 | Models and budget. `0` means free models only. | `.env`, earlier runs | Always confirm the budget |
| 7 | Real people in the recordings: names, emails, phone numbers, record IDs, birth dates | The frames | Always. Write the answer to config `real_people` (true unless the user says only test patients appear) in the first commit; the gates read it from there, so a later change is RED. Demo-looking data is no exception. |
| 7b | Healthcare only, unless the user says the recordings show only test patients: does the user's organization have an agreement covering a model reading this data (for Claude Code: Enterprise with the HIPAA configuration, or zero data retention)? | The user's words | Always. If no or unknown, stop and ask for recordings of test patients. Then follow `build-environment/references/healthcare.md`. |

## Write `clone/config.json`

```json
{"base_url": "http://127.0.0.1:3012", "viewport": [1280, 720], "zoom": 1, "min_target_px": 16,
 "clock": "2026-01-15T09:00:00Z", "routes": ["/"], "source_globs": ["app/**/*.js", "server.py"],
 "personal_data_file": "clone/personal_data.txt", "debug_params": ["debug=1"], "mode": "create", "budget_usd": 0,
 "concurrency": 8,
 "release": {"sync_cmd": "", "deploy_cmd": "", "public_url": "", "health_path": "/__bench/health"}}
```

- `agent_actions`: `[]`. Golden steps are click, fill, select, key and scroll only, so a control the recording opens on hover also opens on click (a hover menu that a click opens too), and a recorded drag also has a click path on a control the screen already shows (a row menu that does the same move). Traces mark such steps `hover` / `drag`.
- `routes`: one concrete URL per screen; grow it as screens are built. The checks sweep these.
- `source_globs`: the app's source files, scanned for wall-clock time and unseeded randomness.
- `personal_data_file`: the personal-data file, one recorded term per line (name, phone, ID, birth date, address). `"none"` only when `real_people` is false. Before the first commit, add it, `clone/private/` (the alias map), `clone/frames/`, `clone/raw/`, `clone/evidence/`, `inputs/`, the videos, `clone/NOW.md` and `clone/notes/reports/` to `.gitignore` (deid_scan REDs if any of them is tracked or not ignored), and run `python3 ${CLAUDE_PLUGIN_ROOT}/skills/verify-benchmark/scripts/git_hooks.py install` so every commit and commit message is scanned inside git itself.
- `debug_params`: any URL parameters the app uses for debugging or prefilling; the checks prove they do nothing.
- `concurrency` (the defaults' *Workflow concurrency*; `next.py --workflow-args` hands it to the workflows as `cap`), `release.*`: copied from the user's defaults (GitHub owner, deploy target, public or private). Scripts read only `config.json`, never the defaults file.
- `release.deploy_cmd` and `release.sync_cmd` may use `{sha}`, `{full_sha}` and `{tree}` (the `git archive` copy `release_chain.sh` ships). Optional: `ready_timeout_s` (default 300), `login_markers` (extra login-page strings), `harness_export_check` (a command `done_check.py` runs, e.g. loading every task in the target harness).
- `release.public_url` stays empty until the first deploy. A public deploy goes live only after the live personal-data scan passes.
- `latency_ms` and `load_budget_ms` (optional): set them only from recorded timing (frame timestamps), log the evidence under *Decisions*, and change them only with the user's say-so. They are thresholds.

## Write `clone/NOW.md`

The one living document you keep current. It is git-ignored (above) and never committed: it holds working prose that may name what the recordings show. The hooks read it from disk: the `State:` line and *Next* drive the stop reminder (items that only wait on a background job start with `waiting:` and never hold the turn open), and *Status* and *Next* are shown again after every compaction. Keep it short enough to read in a minute.

```markdown
# <app> clone: now
State: ACTIVE
## Status
Step 2 of 9 · newest passing commit abc1234 (clone/evidence/ci/abc1234.txt) · live: none yet · concurrency 8 · ETA <time> · $0 spent
## Running
- builder f-codebook (port 3102, since 14:05): screen codebook
## Next
- [ ] waiting: merge f-codebook when it commits
- [ ] brief the summary screen
## Open questions for the user
- Which code-set year? Blocks task wording only; building on FY2019 meanwhile.
## Decisions
- 10-04 latency_ms=800: frames 0412→0413 show an 0.8 s spinner on search.
## Lessons
- 10-04 two sweeps at once timed out; run them one at a time.
```

`State:` is `ACTIVE`, `PAUSED` (the user asked to stop) or `DONE`. Put any other note you write in `clone/notes/` as a titled, dated `.md`.

## Tell the user once: what makes recordings useful

- **Two or three different records per flow** (different customers, orders, patients). Layout measured from one record broke on the second one's longer name.
- **Off-path moments:** cancel, validation errors, empty lists, going back. Most late bugs were in these states.
- **Cursor visible, 1080p or better, no zoom changes mid-video.** A click log (timestamps + targets) turns guessed actions into known ones.
- **A list of the real names and IDs visible**, so the scan can prove none of them reached the clone.

Recordings cannot show hover-only states, keyboard shortcuts or exact timing. List any that a task depends on as open questions.
