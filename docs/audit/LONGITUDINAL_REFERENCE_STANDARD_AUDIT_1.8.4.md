# Accio 1.8.4 — Longitudinal patient-level reference standard audit

Branch `claude/accio-audit-rebuild`, from a20c1bf (1.8.3). Code commit **4067e7f**; this report is in the commit
after it (documentation only). Not merged, not released, `main` untouched. Classification, scoring, thresholds,
NLP rules, extraction, duplicate policies and the 1.8.3 weighting mathematics: unchanged.
This audit concerns the integrity of the expert reference standard; it does not show clinical performance.

## 1. Current workflow (reproduced on a20c1bf)
`review_sample(unit="patient")` groups eligible reports by `patient_key()` and keeps `representative(rs, HIGHEST)`:
the report Accio ranks highest (class, then score). `export_review()` wrote **only that report** per sampled patient.
`review_units()` / `match_labels(REVIEW_ID)` map the returned label to the patient, and `validate()` treats it as the
patient's truth. Reproduced: patient P1 with 3 reports was exported as the single report `p1a` (Accio's Likely).

## 2. The scientific problem
* **Report-level reference standard:** the truth about one report, judged from that report alone.
* **Patient-level reference standard:** the truth about the patient for the study endpoint (here: did the patient
  ever have the finding across the eligible reports).
* **Longitudinal adjudication:** the expert reads all of the patient's reports, in order, and gives one patient-level
  conclusion. A later report can confirm, refute or reinterpret an earlier one.
* **Model-selected representative report:** the report Accio ranks highest. It defines the sampling *stratum* (a
  design variable, legitimately Accio's) but must not define what the expert sees.

Labelling only the model-selected report makes the reference depend on the index test: findings in reports Accio
ranked lower are never seen (missed positives become reference negatives, which inflates sensitivity), and a
positive report later refuted cannot be adjudicated. It is a report-level label, not an independent patient-level
reference standard.

## 3. Implemented workflow
`export_review(sample, path, design, results, policy)` for patient-level samples:
* **Patient labels** sheet: one row per sampled patient — Review #, Review ID, MRN, number of reports, first and
  last report date, **Patient-level reference label**, notes.
* **Reports** sheet: every eligible report of each sampled patient under the same policy (`eligible()`), in date
  order (undated last), grouped by Review ID: "k of n", Report ID (`R:<source>`), date, accession, exam, text, and an
  optional **Report annotation (NOT used as the patient label)** column.
* **About**: Design ID and instructions (read all reports, then one label per patient).
* Key file (separate): Accio class and score of the stratum report, which report that was, and how many reports the
  reviewer saw; design sheet records the review format.
* The app passes all results and the run's policy; the sampling unit is unchanged (one patient = one unit).
* Report-level samples keep the single "Review" sheet.

Safeguards: `label_column_problem()` refuses the annotation column as a label source (the labels dialog shows why
and auto-detection prefers the patient-level label column); `collect_labels()` leaves out an ID labelled both ways
and counts repeats; reports of different patients are never grouped (grouping is by `patient_key()`, so each
no-MRN report is its own patient). De-identification behaviour of review files is unchanged (none applied, as before).

## 4. Statistical integration
Unchanged and re-tested: Design ID, cohort fingerprint, policy, patient unit, recorded strata, inclusion
probabilities, missing-label withholding (1.8.3), unit cross-checks. The patient label is matched once per patient
via Review ID; report annotations are not read by any analysis.

Hand-calculated check (`test_patient_label_is_the_experts_not_accios`): P1 has four reports (Unlikely, **Likely**,
Unlikely, Unlikely; different dates); the expert annotates the Likely report as positive but concludes **negative**
for the patient. Strata (patients, exclude_confirmed): Likely 2 (P1, n1), Possible 2 (P2, P6), Unlikely 3 (P3, P5,
n2); sampled 2/2/2 → weights 1, 1, 1.5. Likely = positive: TP 0, FP 2, FN 1 + 1.5 = 2.5, TN 1 + 1.5 = 2.5, N 7
(each patient once); specificity 2.5/4.5. Likely or Possible: TP 1, FP 3, FN 1.5, TN 1.5; sensitivity 1/2.5.

## 5. Tests (`tests/test_longitudinal_184.py`, 8 tests)
1. All four P1 reports grouped under one Review ID, in date order; one row per patient; nothing of Accio's answer
   in the workbook; no-MRN reports alone; key file records stratum report and reports shown.
2. Reports shown follow each duplicate policy (P5's confirmed duplicate only with include_all; P6's suspected
   duplicate dropped with exclude_confirmed_and_suspected).
3. Expert's patient label (negative) is used, not Accio's selected report; weights and totals as above.
4. Report annotations: refused as label column; read by Review ID they conflict and are left out; with no patient
   labels everything is reported missing and nothing is weighted.
5. Two different labels for one patient → conflict, left out. 6. Missing patient label → weights withheld.
Updated: review-file tests for the new layout. All 1.8.3 weighting tests pass unchanged.

GUI (virtual display): sample created from the app produced *Patient labels* / *Reports* / *About*; the labels
dialog selected Review ID and the patient-level label, refused the annotation column, verified the design and
weighted at patient level.

## 6. Results
* Local: `python -m pytest -q tests` → **202 passed, 1 xfailed, 0 failed**; `python -m pyflakes accio` → clean.
* GitHub Actions run **50075688577** on **4067e7f** (Windows, Python 3.12): 203 collected, 202 passed, 1 xfailed;
  lint, tests, version check, Accio.exe and installer builds succeeded; artifacts *Accio-Windows* and *test-results*.

## 7. Remaining limitations
* The expert sees the reports eligible under the run's policy and date range; reports outside the analysed data
  (other systems, later dates, excluded duplicates) are not shown. The adjudication is longitudinal *within the
  analysed cohort*.
* Report annotations are collected but there is no built-in report-level analysis of them.
* Reviewer workload grows with reports per patient; no cap is applied (by design, so no report is hidden).
* Review samples created before 1.8.4 were single-report and should be treated as report-level judgements of the
  selected report.
* Blinding depends on the reviewer not seeing the key file; report text itself may mention prior impressions.
* Not tested on Windows itself or by installing the built installer. Accio is not clinically validated.

Independent review requested before any merge or release.
