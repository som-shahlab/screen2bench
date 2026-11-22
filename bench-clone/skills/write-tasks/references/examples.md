# Task examples (synthetic; structure only, never copy values into a real task)

The examples use a made-up warehouse returns queue. Your app is different: copy the structure, never the domain,
the wording or a value.

## 1. The anchor (the recorded workflow, with the result the recording shows)

Say the recording shows a clerk working return RT-4410: they open it from the returns queue, read the order, the
shipment tracking and the inspection report, set the resolution to "Refund to original payment", and save a note.

Goal (4 sentences):
> Work return RT-4410 for Jordan Sample. Review the return and every record it rests on, and
> decide how the return should be resolved. Record your decision on the return and leave a
> note that states the facts your decision rests on. Do not change any other return.

What the agent never sees (`metadata`):
- settled_outcome: resolution "Refund to original payment" on RT-4410 (the result the recording shows), plus a note.
- what_makes_it_hard: the deciding facts sit on three screens: the order date (Order tab), the delivery date (Tracking
  tab) and the inspection grade (Inspection report). None of them alone settles it.
- deciding_facts: "returned 12 days after delivery, inside the 30-day window (Order + Tracking tabs)"; "inspection
  grade A, unopened (Inspection report)".
- options: every option of the Resolution control.

The same goal written badly, each sentence doing the agent's work for it:
> Work return RT-4410. Open the Order, Tracking and Inspection tabs and read the order date, the delivery date and
> the grade. Returns inside 30 days in grade A are refunded. The choices are Refund; Replace; Reject; Store Credit.
> Save the note "Returned in 12 days, grade A, refunded."

It walks the screens, lists what to read, states the rule, lists the options and dictates the note, so an agent
that never opens the record still scores. The agent's work is to find those facts and decide; the goal only names
the record, the review and what to leave done.

Evals (points in brackets; each carries a `description` saying what it checks on which record):
- [3] the decision: `{"query": "returns[?id=='RT-4410'].resolution | [0]", "expected_value": "Refund to original
  payment", "points": 3}`;
- [1] a note is saved on RT-4410 (its existence; a contains check only for a term the record itself holds, such as
  the inspection grade, never a word only the agent composes);
- [1] RT-4410 is the only return whose resolution changed (`returns[?resolution_changed].id` == `["RT-4410"]`):
  the unchanged-records check joined to the outcome (RT-4410 having changed, not the chosen option), so it fails
  at reset, where no return has changed;
- no eval on a page read (opening a page saves nothing): a run that skips the Tracking tab or the Inspection
  report lacks the facts, so it misses the decision's points and the rubric naming those facts;
- rubric: the note names the inspection grade;
- rubric: the note says the return came back inside the return window;
- rubric: the note explains why a refund (not a replacement or a rejection) follows from those facts.

Golden path: the recorded steps end to end (queue, open RT-4410, Order, Tracking, Inspection report, resolution,
note, save, confirm). The request's own numbers (golden actions, evals) are reached with real lookups and the
checks the work needs, never with repeats or padding; a faithful task that stays shorter ships, and STATUS says why.
step_by_step has the same steps in plain words; the line where the inspection grade is read starts with
`DECIDING STEP:`.

## 2. A novel task (an exception path the recordings show, on another record: the usual answer is the trap)

Same workflow, its own record built for the task (RT-4471, appended after the recorded rows), and an exception
path the recordings show on another return (a return rejected outside the window): other work than the flow tasks,
which keep the recorded refund.

Goal:
> Work return RT-4471 for Casey Example. Review everything the return rests on, decide how it
> should be resolved, record it and document why in a note.

- settled_outcome: "Reject - outside return window".
- what_makes_it_hard: the item is unopened and grade A, so the usual resolution is a refund. But the tracking shows it
  was delivered 41 days before the return was opened, outside the 30-day window on the order.
- Key checks: [3] resolution == "Reject - outside return window"; [1] resolution != "Refund to original payment"
  (the usual route at this trap), joined with "a resolution is recorded"; [1] RT-4471 is the only return whose
  resolution changed (joined to the outcome, so it fails at reset); rubrics: the note names the delivery date and the window; the note says why the
  item's condition does not decide it.

A second flow task would follow: the same workflow on another record whose facts lead to the same refund, the
deciding fact on a different screen (a damage photo on the inspection report), so its golden takes a different path.

## Goal rewrites

| Bad goal | What is wrong | Good goal |
|---|---|---|
| "Open RT-4410, click the Tracking tab, check the delivery date, then set Resolution to Refund and click Save." | walks the screens and gives the answer | "Work return RT-4410. Review the return and the records it rests on, decide how it should be resolved, record it and document why in a note." |
| "Decide whether RT-4410 should be refunded, replaced or rejected." | lists the options (the answer is one of three) | "… decide how the return should be resolved …" (the control shows its options; the goal does not) |
| "RT-4471 is unopened but late. Record the right resolution." | states a deciding fact | "… review everything the return rests on …" (neither the fact nor where it is) |
| "Refund RT-4471 and email the customer." on a record that is outside the window | the goal orders the wrong action, so the task can only be passed by disobeying it | "Work return RT-4471. Review all its documents, decide the resolution and document your findings in a note." |
| Five tasks "work return RT-1 … RT-5" with the same screens and the same answer | copies: they measure the same thing again, and one copy's finished state can pass the other's checks | the anchor, up to 2 more flow tasks on other records with the recorded result, then novel work (a correction, a cross-screen lookup, a recorded exception path) |

A goal never names a screen, tab, button or field: "Review the return and every record it rests on", never "check
the Tracking tab".

## Checks: intentional, not exhaustive

Test what the task is about and its common traps. If the task removes one outdated item, check that item is gone
AND that the other items are still there; do not check unrelated fields of the record. If the right call is to hold
back (do not send, do not clear), check that it did not happen, joined with an outcome the run must produce, so that
doing nothing never passes. Free text gets one rubric per element it must contain (each deciding fact it names, the
reasoning), never a single catch-all rubric.
