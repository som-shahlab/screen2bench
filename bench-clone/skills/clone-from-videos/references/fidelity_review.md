# Fidelity review: fresh eyes on every screen type

Required once in every build, solo too: right after the first pass, before any reach run (visual first), every
reach run and full `quick_check.py` waits until this review has run (a build that skips it never compares its screens
with the recording at full size). Run it as soon as every screen type has a `clone/trace/screens.md` line whose route
renders, before the per-screen loop and long before Finish. It also runs on its own on a finished build: see
Standalone at the end.

Why it works:
- Fresh context sees what the long build context lost: by the end of a build the frames read early were compacted away.
- Full-size pairs show what thumbnails blur: tab rows, toolbars, column headers and row density.
- Read-only critics cannot collide: each writes its own list and never edits the app.

`$N` = `${CLAUDE_PLUGIN_ROOT}/skills/clone-from-videos/scripts`, `$V` = `${CLAUDE_PLUGIN_ROOT}/skills/verify-benchmark/scripts`.

## 1. Pairs
`python3 $N/review_pairs.py <project>`. For each screen type it pairs the clone's render of the type's screens.md
URL with that screen's own typical recorded frame (blank and loading frames skipped; one of its dialog or
selected-row frames only when the clone's URL clearly shows that state). Both images are copied at full size
to `clone/private/review/`, and `clone/private/review/index.md` lists one line per type, with a note when the frame
is scrolled, shows another record or another state, grouped into 2-4 groups of similar size. It reuses the renders
quick_check wrote when they are newer than the app, so it takes seconds. Types listed under "Not paired" are invisible
to the critics: give them a screens.md line whose route renders and run it again.

## 2. Critics, one per group, all at once
Send ONE message with one Agent call per group in the index: `subagent_type: "bench-clone:critic"` (where that type is
not offered, `general-purpose`), description `critic group <G>`, and as the prompt the brief below with `<project>`
(absolute path) and `<G>` filled in, and `run_in_background: true`. Every build sends the same brief, so the lists are
comparable. Do not wait: while they run, keep building (seed records, tasks, the screens' own frame comparison);
each writes `clone/private/review/diffs_<G>.md` and reports by itself. As each reports: in a solo build that fanned out, apply the shared items yourself (header, nav, `app.css`, seed) and run `fanout.py <project> --fix`, whose background fix units apply every item for their own types; mark their items `[x]` from each unit's report. Otherwise you apply every item yourself, as in section 3.
(Tested headless: the session keeps working and receives each report.)

```
You are a fresh pair of eyes on a web app clone built from screen recordings. Project: <project>. Your group: <G>.

Read <project>/clone/private/review/index.md. For each type in "Group <G>", Read its recording image and its clone
image, each whole, and its text file (the type's interface text as recorded). Read <project>/clone/private/layout.md
once, for the shared header, navigation and colours. Read the app files a type uses (listed at the top of the index)
only to name the selector or file that a fix touches.

Write ONLY <project>/clone/private/review/diffs_<G>.md. Never edit anything else: the main agent applies your list,
and other critics write their own files at the same time.

Per type, a heading `## <type> <screen> <route>`, then every difference you see, most important first. A difference every screen shares (header, navigation, page colours, row height, font) goes once, under a `## shared` heading at the top, never again per type:
1. missing regions, controls and icons: a panel, toolbar, tab, button, menu, field, column or icon the recording
   shows and the clone lacks (each recorded icon drawn, same shape and colour);
2. colours: fills, text colour, borders, with the recorded value when the frame shows it plainly (fill blue-grey);
3. region order and placement: what sits where, side by side or stacked, and in what proportions;
4. labels, tab rows and columns: text that differs, tabs or columns missing, extra or out of order;
5. sizes and density: header and row height, font size, spacing, with the recorded value (row about 26 px).
Also list what the clone shows that the recording does not. One line per item:
`- <what the recording shows> | <what the clone shows> | <selector or file to change>`, for example
`- tab row Summary, Orders, Notes, Results | Summary, Notes | app/screens/chart.js .tabs`.

Never list data values: names, IDs, dates, amounts and record contents differ by design, because the clone shows
invented records. How much each region holds is not by design (fill it from the seed,
never a recorded value): an empty section, a blank value column, fewer rows than the recording's view holds, or a
banner or footer bar on one side only is a missing region, listed under 1. Never write a person's name, an identifier, or a product or company name you see in a frame; write
"logo", "patient name", "date". Interface labels (headings, buttons, column headers, tab names) are what the clone
should copy, so write them exactly as recorded.

A note on a type's index line (scrolled frame, another record, another state) says which parts the two images share:
compare those. When a pair shows nothing to fix, write `- no visible difference`. End with one line per type, without a
leading dash: `T01: 6 items`.
```

## 3. Apply, then check once
Read every diffs file, then apply the items in their priority order, and mark each one in its file as you go: `- [x]`
when applied, `- [-] <why>` when you leave it, with <why> starting with one of the reasons that close an item: "data value",
"already right" or "already applied" (after a shared fix), "not in the recording", "frame pairing defect" (the pair
shows another screen). Any other reason leaves the item open ("deferred", "not built", "not implemented", "open
question", "not in the seed", "partly applied"): a missing panel, column or sidebar is built, with invented seed rows
when the seed lacks them. quick_check warns while
any item is open, because a list read once and set aside changes nothing: two builds got 264 and 274 items and changed
35 and 10 lines. Order: missing regions, controls and icons first, then
colours, order and placement, labels, tab rows and columns, and sizes and density last. Commit after each diffs file
you finish (`bash $V/commit_units.sh review app data clone/trace`), so the fixes are kept if the run stops. A change to the shared header or
`app.css` fixes many types at once, so make it once, from layout.md and the frames, not once per type. Keep the seed's
invented values: a critic's list never asks for recorded data, and the privacy gate would flag it.

Then re-render only the types you changed, `python3 $N/review_pairs.py <project> --types T03,T07`, and Read those pairs
to see the fix landed. Run `python3 $N/quick_check.py <project> --fast`: a fix can move or rename a control a golden
path clicks, and a renamed label then needs its golden step and step_by_step updated to the recorded text. Then commit
`review` with every folder you changed: `bash $V/commit_units.sh review app data clone/trace` (plus `clone/tasks` if a
golden changed), and then run the full `quick_check.py` once on the committed tree (in the background with Bash run_in_background while you keep building;
a full check on uncommitted files is RED). Goldens and privacy must stay GREEN, as before the review.

## Standalone, on a finished build
In the build's project folder, with the plugin loaded, the prompt is: "Run the bench-clone fidelity review on the
finished build in <project>: read ${CLAUDE_PLUGIN_ROOT}/skills/clone-from-videos/references/fidelity_review.md and
follow steps 1-3." The steps need only what a finished build has: the brief, its frames and packets, screens.md and a
clone that starts with its contract's start command.
