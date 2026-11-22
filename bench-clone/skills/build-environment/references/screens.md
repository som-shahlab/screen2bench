# Building one screen

Input: the screen id, its frames, its trace lines, the controls it must contain. Output: one committed screen, plus a list of each control and the frame it cites.

## Match, in this order

1. **Layout and reading order:** the regions an agent scans, in the same places.
2. **Text:** labels, headers and value formats (dates, phones, IDs) as recorded, with aliases for people. The values themselves are surrogates: names, ids, organisations, places and phones from the surrogate generator (`surrogates.py draw`), never a recorded or real-looking value.
3. **Control types:** a dropdown stays a dropdown, a tab stays a tab. Build dropdowns as in-page listboxes (`role="listbox"`), because a native `<select>`'s open list never appears in a screenshot. Keep a native `<select>` only where the original uses one; the sweep reports it as WARN. The same goes for `title` tooltips: a headless screenshot never shows them, so draw any tooltip the recording shows in the page.
4. **Visual style** last. After three rounds that each gain under 0.005 SSIM (structural similarity to the recorded frame, 0–1), change method, never stop: apply each frame_spec and style_diff number literally, rebuild the screen in a new file from its frames and keep the closer one, check the pairing (wrong state or record), or go on to the next screen and come back.

Use real DOM text for everything readable. Image sprites are for icons and chrome only, with `pointer-events: none` and a real element underneath anything clickable. Use an open-licence font with similar metrics in place of a proprietary one.

## App-wide chrome

Chrome that the recorded frames show on every screen (a global header or bar, a left nav) lives in the shared shell, never in a screen file. If your frames show chrome the shell lacks, name it in your report as a question for the lead instead of drawing it: a copy in one screen file leaves every other screen without it.

## Geometry: the agent sees a screenshot

- Work at the config `viewport` (default 1280×720).
- Measure in screen (painted) pixels: what the agent sees. With CSS `zoom`, what `getBoundingClientRect()` reports depends on the browser: Chromium before 128 gives unzoomed layout pixels, 128 and later give painted pixels. The verify scripts detect which and convert; your own measurements must too, or use `transform: scale()`, which reports painted pixels in every version.
- **Targets:** at least `min_target_px` screen pixels each way, and the centre must hit the control itself (no overlay, transparent div or sticky header on top).
- **Long values:** fill the screen with the longest seeded value, not the recorded one; nothing may overflow or clip.

## Behaviour

- **Every visible control does something visible**, matching its trace expectation where one exists.
- **Unrecorded clicks:** an enabled control works as far as the recordings and its type's standard behaviour allow, with recorded data only (no invented records, people or screens). Every value a frame shows in a select, filter or tab set is an option. Disable it only where a frame or the user says so, cited in `clone/disabled.json` as `{"<route>": {"<name>": {"evidence": "frame <video>_t<ms>.jpg" | "user: <answer>"}}}`; a panel with no content needs the same in `clone/empty.json`. No "no rights" or "coming soon" message the original does not show.
- **Wording comes from the frames:** button, tab, column and heading text is copied, not paraphrased; other text goes in `clone/UNRECORDED.md`.
- **Off-path states must work:** cancel after typing, Esc closes dialogs, Back, empty lists, validation errors, clicking elsewhere with a menu open.
- **Status messages** appear next to the control that caused them and say what actually happened.
- **Keyboard:** Tab order follows the visual order; Enter submits where the original does.
- **OS dialogs** (print, save, file pickers) are in-page components styled as recorded.

## Never

- Add pages, panels, fields, help text or hints the recordings don't show.
- Put answers in the page: hidden fields, data attributes, debug panels, prefill parameters.
- Read the wall clock or `Math.random()`.
- Give two elements on one page the same `data-testid` / `data-bench-id`.
- Write a real person's name or ID anywhere, including comments.

## Done

`check_env.py --route <route>` and `sweep_controls.py --route <route>` GREEN against your own server, plus `walk_golden.py --task <id>` for the tasks in your prompt, committed with a message naming the screen id and its frames. REDs on other routes aren't yours: report them. Report anything you could not match, with frame ids, instead of guessing.
