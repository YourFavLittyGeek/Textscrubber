# Accio 1.8.3 — Statistical weighting audit (patient-level weights and nonresponse)

Branch `claude/accio-audit-rebuild`, from 0d06bbe (1.8.2). Code commit **8b21c9c**; this report is in the commit
after it (documentation only). Not merged, not released, `main` untouched. Classification, scoring weights,
thresholds, NLP rules, patient endpoint, duplicate policies and extraction behaviour: unchanged.

## 1. Original defects (reproduced on 1.8.2 code)
1. **Unit mismatch.** `cohort_counts()` grouped by patient only for `key == "MRN"`. The app matches labels by
   **Review ID**, so a patient-level sample was weighted with report counts. On the fixture below, 1.8.2 gives
   Unlikely weight **5.5** and N **15** (reports) instead of **2.0** and **8** (patients) — run against the 0d06bbe
   code tree and recorded during this audit.
2. **Silent nonresponse adjustment.** Weights were N_c / *labelled*_c. When sampled cases lacked labels this
   re-weighted the labelled cases (a missing-at-random assumption) without saying so. The 1.8.2 report's
   statement "non-response is not modelled" was inaccurate; it is corrected in that file with a note.

## 2. Corrected implementation
* `sampling_unit()` accepts only `patient`/`report` (or the keys MRN → patient, Accession → report). **Review ID
  never implies a unit**; `cohort_counts(results, REVIEW_ID)` raises.
* `validate()` takes the unit from the verified design (`provenance()["unit"]`, read from the key file). If labels
  are matched by MRN/Accession and that implies a different unit than the design, nothing is weighted.
* `sampling_weighted(results, matched, unit, strata, …)`:
  - N_c = `cohort_counts(results, unit, policy)`; patient unit = `patient_key()` (a report without MRN is its own
    patient), stratum = class of the highest-ranked eligible report (the same frame as `review_sample` and
    `sampling_design`); report unit = each eligible report by its own class.
  - The design's recorded eligible counts must equal N_c (also checked in `verify_design`), otherwise no weights.
  - n_c (sampled) comes from the design's recorded strata, not from the labels.
* Weighting is never enabled by: an unverified, missing, mismatched or unreadable key file; a design without unit or
  strata; a declared non-Accio design; a unit mismatch (tests below).

## 3. Nonresponse policy
* **Default (`DESIGN_WEIGHTED`)**: weight = N_c / sampled_c, only when every sampled unit is labelled. If any is
  missing, weighted estimates are withheld; the sheet lists sampled, labelled and unlabelled units per class and
  why. Unweighted results for the labelled cases are still given and labelled as such. A missing label is never
  treated as negative.
* **Explicit option (`NONRESPONSE_ADJUSTED`)**, not used by the app: weight = N_c / labelled_c, assuming that within
  each stratum having a label is independent of the true status; reported with best/worst-case bounds (missing
  labels all negative / all positive at the design weight).

## 4. Hand-calculated expected values (`tests/test_weighting_183.py`)
Fixture: 16 reports — P1 (Likely, Unlikely, Unlikely), P2 (Possible, Unlikely), P3 (4 × Unlikely), P5 (Unlikely +
confirmed duplicate Likely), P6 (Unlikely + suspected duplicate Possible), three reports without MRN (Likely,
Unlikely, Unlikely).

| Policy | Patient units L/P/U (total) | Report units L/P/U (total) |
|---|---|---|
| exclude_confirmed | 2/2/4 (8) | 2/2/11 (15) |
| exclude_confirmed_and_suspected | 2/1/5 (8) | 2/1/11 (14) |
| include_all | 3/2/3 (8) | 3/2/11 (16) |

Patient sample (exclude_confirmed): Likely P1 (true), n1 (false); Possible P2 (true), P6 (false); Unlikely P3
(true), n2 (false). Weights 2/2 = 1, 2/2 = 1, 4/2 = 2.
* Likely = positive: TP 1, FP 1, FN 1 + 2 = 3, TN 1 + 2 = 3, N 8 → sensitivity 1/4, specificity 3/4, PPV 1/2.
* Likely or Possible: TP 2, FP 2, FN 2, TN 2 → sensitivity 1/2.
Report sample, same reports: weights 1, 1, 11/2 = 5.5; TP 1, FP 1, FN 6.5, TN 6.5, N 15 → sensitivity 1/7.5.
Other policies (patient): exclude confirmed + suspected 1, 1, 5/2 = 2.5; include all 3/2, 2/2, 3/2.
Missing P3 label: design weights withheld, missing = Unlikely 1, unweighted N 5. Nonresponse-adjusted: Unlikely
weight 4/1 = 4; TP 1, FP 1, FN 1, TN 5; bounds sensitivity 1/2 (missing negative) and 1/4 (missing positive).

## 5. Test results
* Local: `python -m pytest -q tests` → **194 passed, 1 xfailed, 0 failed**; `python -m pyflakes accio` → clean.
* New: `test_weighting_183.py`, 13 tests: counts by unit and policy (and equal to recorded strata), Review ID
  refusal, patient and report weights and confusion totals, other policies, missing label, nonresponse method,
  unit mismatch, validation sheet contents. Earlier weighting tests now pass the design's strata explicitly.
* GUI path (virtual display): review sample → labels → key file → verified patient-level design → weighted, unit
  "patient".

## 6. CI evidence
GitHub Actions run **50053782061** on **8b21c9c** (Windows, Python 3.12): 195 collected, 194 passed, 1 xfailed;
lint, tests, version check, Accio.exe build, installer build succeeded; artifacts *Accio-Windows* (12.9 MB) and
*test-results* uploaded.

## 7. Remaining limitations
* Variance: stratified bootstrap of labelled units; no finite-population correction (conservative for large
  sampling fractions).
* The nonresponse-adjusted method is available only from code, not from the app.
* Review samples made before 1.8.2 (no design ID or strata) cannot be weighted.
* Not tested: the GUI on Windows itself and installing the built installer. Accio is not clinically validated.

Independent review requested before any merge or release.
