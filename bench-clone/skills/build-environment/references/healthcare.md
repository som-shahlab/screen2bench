# Healthcare clones

Read this when the recordings show clinical or administrative healthcare software (records, orders,
billing, scheduling and the like). The one rule: **copy every recorded value exactly as the frame shows it** (names,
ids, dates, organisations, product and header mark text, document bodies); invent only rows that no recording shows.

## Before building

- Never write "HIPAA-compliant" anywhere; the plugin does not certify.
- **Never-ship list (local build material), in `.gitignore` before the first commit:**
  - the videos;
  - `clone/frames/` (with its OCR cache), `clone/raw/`, `clone/evidence/`, `clone/private/`;
  - `inputs/`, the user's materials;
  - `clone/NOW.md` and `clone/notes/reports/`: working prose and agent reports.

## Recorded data

- Copy every recorded value verbatim: patients, staff, the organisation's identity (facility, clinic, payer and vendor
  names, addresses, phone and fax lines), ids, dates, drug names, code values, field labels, status words and form
  numbers, each exactly as the frame shows it.
- A counter or sequence field that a screen builds a recorded identifier from (a claim number as prefix + year +
  zero-padded `idx`) rebuilds the recorded identifier exactly.
- **Documents and images:** rebuild them with a repo script from the recorded text, same layout and fields. No video or
  audio ships, and no recorded pixels (ship_check REDs an image identical to a frame); signatures and faces are redrawn,
  and a barcode or QR code encodes the recorded value.

## Code sets (licensing, not PHI)

| Code set | Ship codes? | Ship descriptions? |
|---|---|---|
| ICD-10-CM / ICD-10-PCS, HCPCS Level II, NDC, RxNorm | yes | yes: public, from CMS / NLM |
| LOINC | yes | yes, with the LOINC attribution notice |
| CPT | only under the user's AMA licence; else use HCPCS Level II or clearly fake codes | **no descriptors** (AMA copyright on codes and text); write short neutral labels |
| SNOMED CT | only with a licence | no, unless licensed |

The header shows the recorded product mark text as DOM text.

## Tasks

- Prefer decisions over data entry, and vary the kind of work across tasks. An eval may carry a short `category`
  label in your own words; none is required.
- A trap (stop, escalate, document) is written only where a recording shows that exception path, on a novel task
  (write-tasks standard, item 1; a flow task keeps the recorded result). The eval checks the documented decision in state, never only free
  text.
- Every value a task needs must be visible on a screen before it is entered (check_tasks enforces this). Clinical
  judgement beyond what the recordings show is out of scope; say so in the task's notes.
- **Port goals** stay verbatim (intake question 1).
- Keep patient timelines consistent: DOB < encounters < orders < approvals < documents sent, and approval windows contain the
  service date unless the task is a trap about exactly that.

## Before release (in this order)

1. The five checks GREEN on the release sha, and `ship_check.sh` GREEN.
2. The user looks at `fidelity.py`'s review sheet and says go. A first public release never happens without that
   sign-off.
3. `release_chain.sh` exports, deploys and checks the live site.
