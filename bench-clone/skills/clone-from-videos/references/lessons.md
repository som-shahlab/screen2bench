Interactive sessions only: a solo (headless) build skips this.

# Lessons from two earlier clones

Two clones of an electronic-health-record system were built from screen recordings and benchmarked with GUI agents over about four weeks. Every rule in this plugin traces back to one of the failures below. Read this once; each lesson names the step or script that now prevents it.

## Mistakes

| What happened | What prevents it now |
|---|---|
| About 65 claims of "done", "100%", "0 dead controls" or "ready" were later disproved. One "0 dead controls" claim stood for 14 days. | Done means a GREEN script log on the current commit (rule 1). |
| Checks used `goto` and element clicks, so they passed screens the agent could not reach or click: tiny targets, overlays, a list that painted 8 of its 15 rows. | Every script clicks at screen coordinates at the agent viewport and never jumps by URL. Screenshot every decisive view at the viewport and look at it. |
| Agents only touch on-path controls, so 500 episodes never found the bugs in cancelled dialogs, Esc, Tab or long text. An overnight control × state sweep found them. | `sweep_controls.py` clicks every control in every state before any episode. |
| Builders added a screen the recordings never showed, and "You do not have rights" toasts on unbuilt controls. | Recordings-only rule; each screen cites frames; controls the recording shows enabled are built working, and disabled only with a frame or user answer in `clone/disabled.json`; the sweep is RED on stub toasts. |
| A port added on-screen flags, a 4.7k-character coaching hint (upstream: 1.8k), doubled step caps and a different observation mode, then reported near-100% scores. The user's verdict: "YOU JUST CHEATED". | Never change goals, hints or evals; a hint may only translate navigation words and must stay about the same length; above-baseline scores are defects. |
| "15/15 at 100%" ran on a build where screenshot-capture URL parameters prefilled the answers. | `check_env.py` proves every debug parameter is inert. |
| At least six times, a platform fault was blamed on the model and paid runs were burned. A replay of 951 actions found 33 clicks that hit a control which then did nothing. | Audits replay the failing click before any `agent/*` label. |
| Minimum target size was set in layout pixels; with page zoom 0.711 a 24 px target painted at 17 px, and agents spent 35 steps clicking 2–3 px beside Save. | Sizes are measured in screen pixels. On Chromium before 128, CSS `zoom` reports DOM rectangles in layout pixels while clicks and hit tests use painted pixels; the scripts detect the browser's zoom model and convert. |
| Step caps were set late, and flat; ported tasks needed 1.6–2.1× the upstream gestures, so 90% of one tier's runs hit the cap. | Caps come from the golden path's gesture count; check_tasks V1 is RED when max_steps is under twice the golden actions. |
| A 2-hour wall-clock limit, a different message-history setting and a mislabelled model made parity numbers wrong. | Match every setting of the baseline run (mode, history, caps, rubric model, max tokens, time limit) and record the model in each trajectory. |
| Pixel tuning for similarity scores ran for days. | Match layout and text first; three rounds with no gain mean change method (screen-loop.md), not stop. |

## Style that worked

- **Real DOM text** for everything readable. Image sprites cut from frames only for icons and chrome, with `pointer-events: none`, and a real element underneath for anything clickable. Scan sprites for vendor logos and names before shipping.
- **An open-licence font** of similar metrics in place of a proprietary one.
- **Disabled only where a recording frame shows it disabled or the user answers so**, each cited in `clone/disabled.json`. A control the recording shows enabled is built working, even if its click was never recorded.
- **Test layout with every seeded record**, not just the recorded one: the second record's longer name broke every column.
- **Status messages appear next to the control that caused them** and say what actually happened. A fake success banner sent one diagnosis the wrong way.
- **Keep commits few and named.** 133 micro-commits had to be squashed into 3 before review.

## De-identification

Recordings of real systems show real people. In the earlier clones, real names, hosts, record IDs and provider IDs leaked into code, comments, a PR body and a live demo; one surname in capitals stayed on a public demo for about a day because the scan was case-sensitive.

1. **Alias at first contact.** Write the alias map when frames are first extracted, before any transcription. Trace text, task data, code and comments use only aliases.
2. **Substitutes look real but are synthetic:** same length and format ("Last, First Middle" stays that shape), 555-01xx phone numbers, a checksum-valid test ID such as NPI 1234567893, a plausible fake address, a generic staff identity (never the person who recorded the video, and never "Test User").
3. **Substitutes must not collide with task data**, or an eval can pass on the wrong record.
4. **Keep what is not personal:** institution and product names the user approves, and training dummies already in the source.
5. **Images count:** delete or redraw sprites that have a name or ID baked in.
6. **Scan case-insensitively, everywhere, every time:** code, comments, tasks, trace, the PR body and the live demo URL, before every commit and deploy (`deid_scan.py`). Breach-test the scan once with a planted term in capitals.
