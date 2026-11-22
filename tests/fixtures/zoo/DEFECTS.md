# Defect zoo: Referral Desk

A small test fixture app for the check scripts (not something the plugin builds). `python3 server.py --port N
--defects a,b` serves it with the named defects switched on; with `--defects ""` it is clean. Its clone config
and tasks are in `../zoo-clone/`.

Each defect is planted where an earlier clone actually broke. Client-side defects live in `app/*.js`,
`app/*.css` and `app/index.html` between `/*D:name*/ ... /*/D*/` (or `<!--D:name--> ... <!--/D-->`). The
server strips the blocks of disabled defects before serving, so the clean build never contains the defect code.
Server-side defects (`reset_satisfied`, `wallclock`, `seed_leak`) are branches in `Store.reset`.

`tests/test_check_scripts.py` serves a copy of this app per test (some with small patches applied) and runs the
real scripts against it. The gate ids in the table (G1-G8) are the check names from the plugin's first prototype;
today the same checks live in `check_env.py`, `walk_golden.py`, `sweep_controls.py` and `fidpack.py`.

| Defect | Behaviour when on | Gate that must catch it | Incident it models |
|---|---|---|---|
| `dead_button` | "Refresh" on the worklist does nothing (no banner, no refetch) | G6 control x state sweep | 151 dead controls found in one clone: buttons that rendered but were wired to nothing |
| `toast_stub` | "Help" shows the toast "You do not have rights to this feature" instead of the help panel | G6 | "No rights" stubs used in place of screens the recordings did show |
| `occluded` | A transparent div covers "Send fax"; a click at its centre hits the div | G6, G5 golden walk | Buttons occluded after a CSS zoom mismatch (layout px vs painted px), so the agent's clicks landed on another element |
| `tiny_target` | The "Settings" header link is 9x9 px | G6 (`min_target_px`) | 11 px click targets that a screenshot agent cannot hit reliably |
| `url_only` | The "Settings" header link is removed; `/settings` is still reachable by URL | G5 (click-only golden walk) | A Referrals page that could only be reached by typing its URL |
| `prefill_param` | `?prefill=1` prefills the Send fax dialog's Fax number with the fax on file and adds a hidden div showing it | G3 debug-param scan | Capture/answer URL params left in the build, leaking the answer on 15/15 tasks |
| `reset_satisfied` | Reset sets R2 to `status="sent"`, `sent_to=<fax on file>`, so zoo-easy-1 passes with no action | G2 (task must fail on the reset state) | Credit awarded on page arrival: the seeded state already satisfied the evals |
| `nan_date` | Received dates render as "NaN/NaN/NaN" | G4 render check | NaN dates on 60 charts after a date-format change |
| `console_error` | Rendering the worklist calls `console.error('render failed')` | G4 | Console errors that signalled a broken render nobody looked at |
| `wallclock` | Reset stores `generated_at = time.time()`, so two resets with the same seed differ | G1 determinism | A Refresh that read the wall clock, so the state (and the evals) changed run to run |
| `seed_leak` | Reset keeps the previous state's notes, fax_log and statuses | G1 | VeriEnv reset-seed errors: a reset that did not restore the seed carried one episode's actions into the next |
| `dup_ids` | "Back to worklist" also carries `data-bench-id="send"` (two per page) | G3 | Test-id prefix collision: two controls resolved to the same id |
| `invented_page` | Adds a "Reports" header link to `/reports`, a page with a table that no recording shows | G7 route/screen coverage | An invented Auth/Cert page with no source in the recordings |
| `fidelity_shift` | The detail panel gets `margin-left: 120px` and a different background | G8 visual fidelity | Pixel regressions that moved or recoloured recorded screens |
| `off_path_cancel` | After any typing in the Send fax dialog, "Cancel" stops closing it | G6 (state sweep explores off-path sequences) | Off-path state bugs: controls that work on the golden path but break after an unexpected sequence |

Variant (expected WARN, not RED): `native_select` adds a native `<select>` "Language" to Settings. The sweep
reports it as WARN, because a native select's option list never appears in a screenshot.

Seed-7 values used by `../zoo-clone/tasks` (from `seeded_state(7)`): R2 fax on file `555-0168`, R3 fax on file `555-0112`.
