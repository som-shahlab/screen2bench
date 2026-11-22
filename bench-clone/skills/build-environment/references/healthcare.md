# Healthcare clones

Read this when the recordings show clinical or administrative healthcare software (records, orders,
billing, scheduling and the like). The one rule: **the recordings may hold real patient data; nothing that ships may.**
"Ships" means every tracked file, the whole git history (contents, commit messages, file names), the export, the
deployed site, and every screenshot sent to an episode model.

## Before building

- **Coverage of the model reading PHI** is intake question 7b. Never write "HIPAA-compliant" anywhere; the plugin
  checks what ships, it does not certify.
- **Never-ship list, in `.gitignore` before the first commit:**
  - the videos;
  - `clone/frames/` (with its OCR cache), `clone/raw/`, `clone/evidence/`, `clone/private/` (the alias map: it
    re-identifies everyone);
  - `inputs/`, the user's materials (source goals name real people);
  - `clone/NOW.md` and `clone/notes/reports/`: working prose and agent reports that may quote what the recordings show;
  - the personal-data file. It lists every recorded value of the 18 Safe Harbor types (names of patients, relatives
    and staff, dates other than year, phones, faxes, emails, SSNs, MRNs, member/account/claim/auth/referral/NPI/licence
    ids, device serials and lots, addresses, ZIPs, URLs), and each surname on its own line.

## Replacement data

- Use `surrogates.py map` on the transcribed records (its header lists the formats); its map goes to `clone/private/`.
  Patients, staff and the organisation's identity (facility, clinic, payer and vendor names, logos, addresses, phone
  and fax lines) get surrogates unless the user says the organisation is public. Keep drug names, code values, the
  facility type, UI words and national programs (Medicare, Medicaid).
- Non-identifying recorded text (field labels, code systems, status words, form numbers) is kept verbatim; only
  people, ids, organisations and brands go through the surrogate map.
- A counter or sequence field that a screen builds a recorded identifier from (a claim number as prefix + year +
  zero-padded `idx`) is surrogated like the identifier itself; `privacy_gate.sh` reads the rendered screens.
- **Keep the clinical facts the tasks need, and change what makes them someone.** An expired document stays
  expired, with the dates shifted. A rare diagnosis can stay if the task depends on it; then drop the ZIP to 3 digits
  and shift the age.
- **Documents and images:** regenerate them with a repo script from synthetic data, same layout and fields. No video or
  audio ships, and no recorded pixels (deid_scan REDs an image identical to a frame); signatures, faces, barcodes and
  QR codes are drawn fresh or omitted.
- **NPIs:** `surrogates.py` gives every `npi` a wrong check digit: a valid one may belong to a real clinician.

## Code sets (licensing, not PHI)

| Code set | Ship codes? | Ship descriptions? |
|---|---|---|
| ICD-10-CM / ICD-10-PCS, HCPCS Level II, NDC, RxNorm | yes | yes: public, from CMS / NLM |
| LOINC | yes | yes, with the LOINC attribution notice |
| CPT | only under the user's AMA licence; else use HCPCS Level II or clearly fake codes | **no descriptors** (AMA copyright on codes and text); write short neutral labels |
| SNOMED CT | only with a licence | no, unless licensed |

Vendor logos, product names and trademarks stay off any public deploy. The clone looks like the workflow, not the brand.

## Tasks

- Prefer decisions over data entry, and vary the kind of work across tasks. An eval may carry a short `category`
  label in your own words; none is required.
- A trap (stop, escalate, document) is written only where a recording shows that exception path, on a novel task
  (write-tasks standard, item 1; a flow task keeps the recorded result). The eval checks the documented decision in state, never only free
  text.
- Every value a task needs must be visible on a screen before it is entered (check_tasks enforces this). Clinical
  judgement beyond what the recordings show is out of scope; say so in the task's notes.
- **Port goals** stay verbatim except identifiers: `surrogates.py apply` puts each through the alias map (intake
  question 1).
- Keep patient timelines consistent: DOB < encounters < orders < approvals < documents sent, and approval windows contain the
  service date unless the task is a trap about exactly that.

## Before release (in this order)

1. The five checks GREEN on the release sha. `deid_scan.py` (full scope includes history) and `carry_over.py` are GREEN.
2. A **phi-reviewer** agent on the export and the running clone (`bench-clone:phi-reviewer`); fix every finding, re-run 1.
3. The user looks at `fidelity.py`'s review sheet and the phi-reviewer report, and says go. A first public release
   never happens without that sign-off.
4. `release_chain.sh` scans the export again before deploy, and the live site after.
