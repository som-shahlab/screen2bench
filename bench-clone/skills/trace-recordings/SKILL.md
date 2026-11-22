---
name: trace-recordings
description: Turn 1-10 screen recordings into a step-by-step action trace (screen, action, visible effect) that serves as the build spec and test oracle for a cloned app. Use after intake (clone/config.json exists) in a bench-clone project, or whenever recordings need to be transcribed into actions.
---

# Trace the recordings

The trace records, for every visible change in every video: the screen before, the action, and what visibly changed. Builders build from it, the sweep's expectations come from it, and tasks are written over its flows. A vague trace means vague screens and weak checks.

Don't build anything during this step.

## Procedure

1. **Aliases first.** Every recording may show real people: write `clone/private/aliases.md` now (real term → synthetic substitute, rules in the clone-from-videos skill's `references/lessons.md`) and put the real terms in the personal-data file (`personal_data_file` in config). Both stay out of git, with `clone/frames/`. Everything from here on uses only aliases.
2. **Frames.** Run:
   ```
   python3 ${CLAUDE_SKILL_DIR}/scripts/extract_frames.py <video> [<video> ...]
   ```
   It keeps a frame wherever the screen changes (threshold set per video just above the frame-to-frame jitter of a still screen), always keeps the last frame, and writes per video: `clone/frames/<video>/` (frames + `index.json`), contact sheets `sheet_N.jpg`, and a draft trace `clone/trace/<video>.draft.jsonl` with one line per transition.
   - Review the contact sheets, not single frames. Open a frame only where a sheet is ambiguous.
   - Missed a change (dialog, typed text)? Rerun that video with `--threshold 0.002`. Flooded with cursor-only frames? Use `--max-per-min 30`.
3. **Screen list.** Write `clone/trace/screens.md`: one line per distinct screen in the sheets, `sNNN | /route | description` (the format clone-from-videos step 3 gives). Ids are `s` plus three digits and are the only screen names anyone may use; only you edit this file. Commit it with `bash ${CLAUDE_PLUGIN_ROOT}/skills/verify-benchmark/scripts/commit_units.sh screens clone/trace/screens.md`; builders work in this same checkout and read it there.
4. **Annotate.** One `bench-clone:builder` per video part (unit id `trace-<part>`), up to the workflow concurrency (`concurrency` in `clone/config.json`) at once, starting the next as each finishes. Builders share this checkout and never run git themselves, so each prompt gives: the project dir, the unit id, its one file `clone/trace/<part>.jsonl`, the absolute paths of its frames (they are git-ignored) and of `${CLAUDE_SKILL_DIR}/references/trace-format.md`, the check (`deid_scan.py clone/trace/<part>.jsonl` GREEN), the commit command `bash ${CLAUDE_PLUGIN_ROOT}/skills/verify-benchmark/scripts/commit_units.sh trace-<part> clone/trace/<part>.jsonl` (`--final` before the unit id on its last commit), and the JSON to return: `{"status": "done" | "partial", "sha": "<last commit>", "next_line": <n or null>, "new_screens": ["<id>"], "notes": "..."}`. Each builder commits every 10 finished lines and returns by about turn 35; a `next_line` means start a new builder from that draft line (never resume the old one: its context is full of frames). A part is at most about 60 draft lines: cut longer videos at a screen change (`ffmpeg -ss <start> -to <end> -c copy`) and treat the parts as separate videos. As each returns, add its `new_screens` to `screens.md` yourself.
5. **Done when:** every draft has been moved to `clone/.trash/` and no `TODO` remains (`grep -l TODO clone/trace/*.jsonl` prints nothing), every `screen` value is in `screens.md`, and `python3 ${CLAUDE_PLUGIN_ROOT}/skills/verify-benchmark/scripts/deid_scan.py clone/trace` is GREEN.
6. **Report to the user** in one message:
   - the screens found, and which video shows each;
   - controls exercised in only one video, or on only one record (layout may break on other data);
   - anything the videos cannot show that a task will need (hover states, shortcuts, timing), as questions; in a solo build, write these under Open questions instead of asking.

## Rules

- **Never write a real name, phone, email, ID or birth date into the trace.** Use the alias.
- **Mark guesses.** When the cursor or effect is ambiguous, set `source: inferred` and `confidence` below 0.5. A guess marked certain becomes a wrong test.
- **Keep off-path moments:** cancels, validation errors, empty lists, menus opened and dismissed. They become sweep states.
