# The per-screen loop

The clone is judged screen by screen against its recording. Put the two side by side and a person notices the
layout first (a region missing, moved or resized), then the colours (a header, sidebar or selected row filled
differently), then the parts one side lacks (a tab row, a column, a button), then the text. While one of those stays,
the screen reads as a different screen, however many smaller things are fixed. So the loop works one screen at a time
until nothing structural is left, and that is where most of the build's work goes.

## Per screen, workflow screens first

The loop starts after the first pass and the fidelity review (SKILL.md steps 3 and 6), before reach runs and tasks:
visual first. It deepens every screen. Commit at milestones (a screen group closed), not after every re-shoot.

1. **Shoot.** `python3 $N/compare_sheet.py <project> --screens <sid> --pair` writes the recording frame and your clone
   side by side at full size, with the best-matching frame chosen, plus frame_spec's measured differences (bands,
   panels, colours, sizes). Read the pair at full size, not a thumbnail.
2. **List** in `clone/private/review/<sid>.md`, in your own words, under two headings:
   - `### Structural`: what a person comparing the two images would point at first.
     - A region, panel, toolbar, tab, column, button, field or icon on one side only.
     - A region in another place, order or proportion.
     - A region filled, banded or bordered in a visibly different colour (header, sidebar, table header, selected row).
     - Text size or row spacing that changes how much fits.
     - The whole content starting higher or lower (or left or right) than the recording, even when everything
       inside it matches: a taller or extra band above it (a title line, a larger mark, a margin). Each style_diff
       `layout:` line is one of these.
     - A label with different words.
     - Content missing where the recording has it: a section, list or value column the recording shows filled and
       the clone shows empty or blank, fewer rows than the recording's view holds, or a banner, alert or footer bar on
       one side only. Values differ by design; how much content fills each region does not. Fill it from the seed
       (surrogate values, never recorded ones).
   - `### Detail`: one element a few pixels off, near shades, glyph shape, radius.
   - Never list data values (the seed is invented on purpose) or the neutral wordmark that replaces a recorded logo
     or product mark (privacy keeps it; give it the recorded mark's size, box and colours). A header product or vendor
     mark is never matched as a label: it stays the neutral mark, whatever the pair shows.
3. **Fix every structural item**, most visible first, in that element's own rule rather than a page-wide change.
   App-wide chrome (a global header or bar, a left nav the recording shows on every screen) is fixed once in the
   shared shell, never drawn in a screen file; a builder that sees it missing names it as a question for the lead.
4. **Re-shoot and re-list.** An item is closed only when the new pair shows it gone: mark it `- [x]` (the scoreboard
   counts every other item under Structural as open, and `- none` when nothing is left). If the look score drops, the
   fix moved something else; find what.
5. **Repeat while a structural item remains**, then fix the detail items.
6. **Fresh eyes on one screen (optional; the build-wide fidelity review in fidelity_review.md is not).** When your list has no structural item left, you may give
   one `bench-clone:critic` the same pair at full size, without your list. A builder reviewing its own screen sees what it meant to build; a fresh reader sees what is
   there. The critic writes its own close file, `clone/private/review/<sid>.critic.md`, under the same two headings
   (`- none` under Structural when it finds nothing); the scoreboard counts its items as open. If the critic names a
   structural item, go back to step 3.
7. Move to the screen the scoreboard's Next line names.

Run the loop's critics in the background (`run_in_background: true`) and keep fixing the next screen while they
run; apply each report as it lands. The standard per screen does not change.

## When a screen stops improving

After three re-shoots that close no structural item, change method instead of repeating the same move. Try one rung
at a time:
1. apply each frame_spec and style_diff number for that screen literally;
2. optionally, ask a fresh critic about that single pair;
3. rebuild the screen in a new file from its frames, and keep whichever pair is closer;
4. check the pairing with review_pairs (wrong state or wrong record shown);
5. go on to the next screen and come back after one pass over the others.

This is a change of method, never a reason to stop: a screen left with structural differences is fidelity nobody else
will recover.

## Checks while you build

The full quick_check and reach runs take minutes. Run them in the background (Bash run_in_background) and keep building while they run,
once per commit that changed what they measure (one full check per 15 minutes); never end a turn while a background
task you started is still running. A second reach run on the same
project waits for the one running (and reuses its result when the files are the same) instead of starting another
browser. Between runs, `quick_check.py --fast`
is enough for the screen you are fixing.
A reach run that stops at its page or time limit is the checker's problem: note it as a gap and keep running this
loop, which needs no reach run (the scoreboard's Next line moves here); after a time limit, the next reach run
takes `--timeout 600`. Never add or cut records or controls to fit a
checker.
