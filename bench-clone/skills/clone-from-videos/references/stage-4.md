# Stage 4: the per-screen loop on every remaining screen

Goal: the screens that exist but differ from their recording come closer to it. Without it, nobody
ever puts a screen next to its recording. This is where most of the remaining time should go (references/screen-loop.md); move on when every screen's structural list is empty or its screen is on the method ladder.

## One round
1. `python3 $N/compare_sheet.py <project>` puts every screen next to its recording. `python3 $N/frame_spec.py
   <project> --base-url <url> [--screen sNNN]` names each difference in numbers (a band or panel the frame has and
   yours lacks or paints another hex, sizes, font and row heights). The full quick_check's `look` and `style` lines
   list the screens and elements furthest from their frames, worst first, with both values.
2. The fidelity review (`references/fidelity_review.md`) ran right after the first pass (a hook holds reach runs until it
   does); run it again with `review_pairs.py <project> --types <changed types>` for the types you changed since.
3. Fix the worst differences first: layout and regions, then colours, then missing tabs, columns, controls and text.
   Change the element's own rule; a page-wide font size or colour fixes a few mismatches and makes more.
4. Commit and run the full quick_check in the background (Bash run_in_background) while you keep building; when it reports (advisory REDs do not hold you), `stage.py --next`.

As many rounds as the screens need. If you ran critics, mark each critic item as fidelity_review.md says; an item still open when you move on goes under
UNVERIFIED with its reason.
A round that makes any check worse than stage 3 left it (a golden path RED, a task gone, a screen unreachable) is
fixed or reverted with `stage.py --revert`: polish never costs a working task.
