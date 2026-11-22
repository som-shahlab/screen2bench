Interactive sessions only: a solo (headless) build skips this.

# The final report: `clone/REPORT.md`

The user should be able to open the link, follow the walkthrough beside the videos, and see that the clone matches. Every number comes from a script log or `clone/runs/*/trajectory.json`, with its path. `done_check.py` looks for each heading below.

```markdown
# <App> clone: report (<date>, commit <sha>)

## Link
<public URL>. Opened with no login on <date>; health reports commit <sha>.

## Pages and features
| Page / feature | Route | What works | Recording (video URL + timestamp) |

## Tasks and scores
| Task | Difficulty | What it asks | Model | Runs | Mean score | Audited clean |
Model, arm and money spent. Every attempt is listed, including infra reruns.

## Intended quirks
Behaviour copied from the platform on purpose (delays, spacing, odd defaults), each with the frame or timing that shows it.

## Unintended quirks
Known differences from the recordings, and anything not built because it wasn't recorded.

## Fidelity
`fidelity.py` totals (text recall, layout share, SSIM, coverage; same-state pairs) with the log path, and the link to its
REVIEW.md pairs. Each pair the user rated, with their rating, and what changed after.
Compared with the original: `rank_check.py` result (models, tasks, tau with CI, pairs kept/reversed, average shift) and how many golden paths reached the goal on the original; or "no original available".

## Personal data
`personal_data_file` answer; deid_scan and carry_over results on the released commit (log paths); for real-patient
recordings, the phi-reviewer report path and the date the user approved the release.

## Walkthrough
Numbered steps a person can follow in the clone, each paired with the YouTube URL and timestamp (`&t=123s`) showing the same moment in the original.
```

- Keep it short: one row per page or task, one line per quirk.
- If something can't be checked (a hover state, exact timing), say so under *Unintended quirks* rather than leaving it out.
