# Stage 2: behaviour an agent can use

Goal: every recorded control works the way that kind of control works, and an agent that sees only a 1280x720
screenshot can find and use it. The agents scored on this clone never see your code; a control they cannot see or
that does nothing when clicked is a task they fail for a reason the real app does not have.

## Conventions the real app keeps
- Every list has its kind's one-click entry to a record (the row's name or id is a link), visible in the first 720 px
  where the recording shows it there. Clicking the row body only selects it, as in most such apps; the link opens it.
- Primary actions (Submit, Save, Send, the open button) sit where the recording shows them; when the recording shows
  one without scrolling, it is visible without scrolling here.
- A search box filters its list by what is typed; a sort or filter reorders or narrows it; a nav item or tab opens the
  screen or panel it names; a dialog opens over its page and closes. An agent looking for a record tries search first.
- A recorded control whose screen you have not built: build that screen with the recorded title and the content the
  recording shows (a screen the recording never opens gets a page with its title and an empty state). Never remove a
  recorded control, and never a look-alike that does nothing or leads somewhere else: agents click inert look-alikes
  again and again.
- A recorded control no frame shows clicked still works: a form's primary button posts its form and, when its label
  names a recorded screen the action leads to, opens it; text the recording shows clicked, or draws as a link and that
  names a recorded screen, opens that screen; each in its recorded place and look. quick_check's inert step
  (dead_controls.py --inert) names the built screens that fit; with none, ask.
- After every submit, save or send: the recorded confirmation with its wording, and the state change. An agent that
  sees no feedback submits again.
- Dropdowns open as the recording shows them; an in-page list's options show inside the 1280x720 view.
- These conventions never move, compress or reorder a recorded layout. A page longer than the viewport scrolls as in
  the recording; when the recording scrolls to a control, the golden path scrolls there too. A control below 720 px at
  this size gets a scroll step even when the recording's taller window showed it without one. Where the recording
  shows a control, it wins; a convention fills only what no frame shows.

## How to see what an agent sees
The full quick_check walks every golden path in the visible viewport and reports, per step, what an agent could not
do: a target it cannot see, a click that changes nothing on screen, a required field the state never stores. `reach`
lists recorded screens no click from `/` opens. Fix the clone where it differs from the recording: move the control
where the recording has it, give the click its route, show the feedback. Never shrink, hide or resize a control to
make a check pass; that makes it harder for the agent, not easier.

Work from the evidence file the check names (`clone/evidence/quick-<sha>.txt`), worst first. When a fix changes a
golden path's screens, `python3 $N/quick_check.py <project> --fast` re-walks only what changed; run the full check
once at the end of the stage, in the background (Bash run_in_background) while you keep building, acting on its result when it reports. Re-run the full check only
after a commit that changed what its REDs measure; between runs, fix with --fast. A RED that does not move after
three fixes changes method (references/screen-loop.md).

Everything from stage 1 still holds: fidelity to the frames, privacy. This stage must not make
any check worse than stage 1 left it; if it does, fix it or `stage.py --revert`.
