# Accio 1.8.2 — Final cohort-consistency and validation-provenance audit

Branch `claude/accio-audit-rebuild`, started from 6445ad6 (1.8.1). Code commit **ea5ca00**; this report is in
the commit after it (documentation only). `main` not modified, nothing merged, no release published.
Scoring weights, thresholds, classification definitions and the default highest-class patient endpoint: unchanged.

## 1. Defects and corrections
| # | Defect (reproduced) | Correction | Status |
|---|---------------------|------------|--------|
| 1 | `export()` used the selected policy for the patient roll-up, Study summary and Exclusions, but `class_paths`, `measurement_followup`, `finding_followup`, `timeline` (via `followup._patients`) used the default policy. With *exclude confirmed + suspected* or *include all*, the Follow-up, Follow-up findings, Timeline sheets and the Patients "Class over time" column described a different cohort. Reproduced by running the new test against 6445ad6: 2 of 3 policy cases fail there. | `policy` is now a **required** keyword argument of all five follow-up functions and of `undated_in_followup`; `export()` passes the one policy it resolved. No call site relies on a default (GUI and CLI reach these only through `export()`, which takes the policy from the run settings). | Fixed |
| 2 | Choosing "Accio stratified review sample" enabled cohort-weighted estimates for any label file, without checking that the labels came from that sample, cohort or policy. | Review sample gets a **Design ID** (in the reviewer workbook's *About* sheet and the key file) and a **cohort fingerprint** (SHA-256 over unit, policy and every eligible unit's review ID and class). The key file stores fingerprint, policy, unit, strata, eligible/sampled counts, inclusion probabilities, weights, seed, date and every sampled review ID. `verify_design()` requires: same Design ID in labels and key, same policy, same fingerprint for the current results, and no label for an unsampled case. Weighted estimates are computed only when verified; otherwise unweighted, with the reasons written on the validation sheet and shown in a warning. Any other declared design is never weighted. | Fixed |
| 3 | Mixed MRN / no-MRN cohorts: the review sheet showed a no-MRN report's internal id in the MRN column, and MRN matching could not reach it, so its label was silently lost. | Every sampled unit has a **Review ID**: the MRN (patient unit), "(no MRN) <source>" for a report without MRN (its own patient, never merged), or "R:<source>" in a report-level sample. Labels are matched on Review ID (the labels dialog picks it automatically). Unit of analysis is stated. *Unmatched labels* and *sampled cases without a label* are reported separately. | Fixed |

## 2. Cohort-consistency results (`tests/test_patch_182.py::test_one_cohort_through_every_sheet`)
Fixture: patient A with a1 (5 mm), a2 = confirmed duplicate with a different date and size (9 mm), a3 (6 mm);
patient B with b1, b2 = suspected duplicate with a Left PCOM aneurysm (Likely), b3. Checked in the exported workbook:

| Policy | Patients: A / B reports | A Left MCA first→last (n) | B PCOM in Follow-up | B class over time | Exclusions | Reports in research analyses |
|---|---|---|---|---|---|---|
| exclude_confirmed | 2 / 3 | 5→6 (2) | yes | Unlikely → Likely → Unlikely | a2 | 5 |
| exclude_confirmed_and_suspected | 2 / 2 | 5→6 (2) | no | Unlikely → Unlikely | a2, b2 | 4 |
| include_all | 3 / 3 | 5→6 (3) | yes | Unlikely → Likely → Unlikely | none | 6 |

Timeline rows per patient and Follow-up findings report counts agree with the Patients sheet in all three cases.
All three pass on ea5ca00.

## 3. Sampling-provenance safeguards (tests)
* Verified sample (same design, cohort, policy): weighted estimates given, design shown as "verified (design …)".
* Not weighted, with reasons, in each of: another cohort (one extra report), another policy, labels file without
  Design ID, wrong Design ID, labels for unsampled cases; and when Accio's design is declared with no key file.
* A convenience sample is never weighted, even if marked verified by mistake.

## 4. Mixed-identifier validation
* A cohort of 6 Likely and 10 Unlikely patients with MRNs plus 4 reports without MRN: the patient-level sample has
  one row per unit; each no-MRN report has its own Review ID; all 20 labels match (0 unmatched).
* Matching the same labels by MRN reports the 4 no-MRN labels as unmatched (warning), never drops them silently.
* A skipped case is reported as "sampled cases without a label".
* Report-level samples use "R:<source>" IDs and match.
* GUI path, run under a virtual display: review sample created from the app, labels filled, labels dialog picked
  Review ID and the Design ID, key file verified, 20/20 matched, weighted estimates enabled.

## 5. Test and CI results (actual)
* Local: `python -m pytest -q tests` → **181 passed, 1 xfailed, 0 failed**; `python -m pyflakes accio` → clean.
* GitHub Actions run **49984181258** on **ea5ca00** (Windows, Python 3.12): 182 collected, 181 passed, 1 xfailed;
  lint, tests, version check, Accio.exe build and installer build succeeded; artifacts *Accio-Windows* and
  *test-results* uploaded.
* The xfail is the known measurement case "Bilateral MCA aneurysms, right 5 mm and left 3 mm".

## 6. Remaining limitations
* The fingerprint ties a sample to the cohort's units and classes. A re-run with a changed profile that changes any
  class breaks verification (by design: the recorded probabilities would no longer hold).
* Older review samples (made before 1.8.2) have no Design ID and cannot be verified; their results are unweighted.
* Non-response among sampled cases is reported but not modelled: weights use labelled counts per stratum.
  **Correction (1.8.3):** this statement was inaccurate. Dividing by labelled counts silently re-weighted for
  missing labels, and with Review ID labels the cohort counts were report-level for patient samples. Both are
  fixed in 1.8.3; see FINAL_STATISTICAL_WEIGHTING_AUDIT_1.8.3.md.
* Not tested: the GUI on Windows itself, installing the built installer, type checking.
* OCR is not built in; sides written after values in lists are not split.
* Accio is not clinically validated.
