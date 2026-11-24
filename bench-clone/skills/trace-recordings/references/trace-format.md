# Trace line format

One JSON object per line in `clone/trace/<video>.jsonl`. Each draft line is one transition from `frame` (before) to `frame_after` (after); keep both.

| Field | How to fill it |
|---|---|
| `screen` | Screen id before the action, from `clone/trace/screens.md`. For a genuinely new screen, use a new id and list it in your report; the orchestrator adds it to `screens.md`. |
| `observation` | One sentence: what is visible and relevant (selected row, open dialog, field values), values as recorded. |
| `action.type` | `click`, `double_click`, `right_click`, `type`, `key`, `scroll`, `drag`, `select`, `hover` (a tooltip or preview opens with no click: keep the line when the tooltip shows content the clone must render), `wait`, or `none` (state changed with no visible action; say what is unknown in `notes`). There is no URL action: agents don't type URLs. |
| `action.target` | The control's visible label exactly as rendered ("Ship order", not "the ship button"). |
| `action.text` / `action.key` | For `type` and `key` actions, exactly as typed. |
| `expectation.screen` | Screen id after the action. |
| `expectation.changes` | 1–4 short, visible, checkable effects: `"dialog 'Ship order' opens"`, `"row R2 status shows Shipped"`. Never an intention ("user wants to send"). |
| `source` | `eventlog` (from a click log), `human` (unambiguous in the frames), `inferred` (best guess). |
| `confidence` | 0.9+ only when the cursor is on the target, or no other control could cause the effect. Below 0.5 when guessed. |
| `notes` | Optional: uncertainty, a second action, an alternative target. |

## Example

```json
{"video":"rec1","t":41.2,"frame":"rec1_t00412","frame_after":"rec1_t00431","screen":"order_detail",
 "observation":"Order R2 detail; status Pending; no tracking number",
 "action":{"type":"click","target":"Ship order"},
 "expectation":{"screen":"order_detail","changes":["dialog 'Ship order' opens","Tracking number field is empty"]},
 "source":"human","confidence":0.9}
```

Bad: `"changes": ["ships the order"]`. It is an intention, it isn't visible, and nothing can check it.

## Awkward transitions

- **Nothing visibly changed** (cursor only, caret blink): delete the line.
- **Two actions in one transition:** if the state between them matters, rerun `extract_frames.py` on that video with a lower `--threshold`. Otherwise annotate the first action and name the second in `notes`.
- **Ambiguous target:** pick the nearest or most likely control, set confidence ≤ 0.5, and name the alternative in `notes`.
