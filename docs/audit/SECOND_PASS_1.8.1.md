# Accio 1.8.1 — Second-pass audit report

Branch `claude/accio-audit-rebuild`. Baseline: fd9b650 (1.8.0), 122 passed + 1 expected failure, working tree clean,
CI triggered only by pushes. Code changes are in b2c7b1d; this report is in the commit after it. Nothing merged
into `main`, no release published, the original branch `claude/festive-euler-l0h68q` untouched.
Scoring formula, weights, thresholds and class definitions: **unchanged**.

## A. Defect register
| # | Sev. | File / function | Reproduction | Root cause | Fix | Test | Status |
|---|------|-----------------|--------------|------------|-----|------|--------|
| 1 | High | research.match_labels, cohort_counts, review_sample, sampling_weighted, learn_weights, inter_rater; export Study summary | Confirmed duplicate counted in validation/sampling but not in Patients sheet | Each module filtered duplicates itself (or not at all) | `eligibility.py`: one policy (exclude_confirmed / exclude_confirmed_and_suspected / include_all) used by all; Exclusions sheet with provenance | `test_every_module_uses_the_same_cohort` (3 policies) | Fixed |
| 2 | High | research.match_labels (Accession) | Two reports with the same accession matched one label twice | No de-duplication of label matches | One row per label | same test | Fixed |
| 3 | Med | research (patient endpoint) | — | Only "highest class" existed, undocumented | `representative()` (highest/latest/earliest), earliest & latest class in Patients sheet; default unchanged | `test_patient_endpoints_are_distinct` | Fixed (default endpoint kept; see E) |
| 4 | Med | gui.LabelsDialog | "00123"=yes and "123"=no both kept | Ids not normalised | `collect_labels`: norm_id, conflicts left out | `test_conflicting_and_repeated_labels` | Fixed |
| 5 | High | followup._norm_text | Arabic reports with different words compared equal (all non-ASCII deleted); "1.5" = "15" | ASCII-only regex | NFKC + casefold, all letters/digits/marks kept, decimal point kept | `test_unicode_normalisation` (8 cases) | Fixed |
| 6 | Med | followup.find_duplicates | Same file filed under two MRNs was a confirmed duplicate | File hash treated as identity | Confirmed only with the same/both-missing MRN, else flag | `test_identical_file_is_not_patient_identity` | Fixed |
| 7 | High | ingest.extract_document, pipeline | Partial PDF with no finding on readable pages reported as Unlikely | PARTIAL treated like EXTRACTED | Page-level detail; `guard_incomplete`: no finding → Not analysed; finding → kept with note; partials out of research analyses; `--include-partial` override recorded | `test_pdf_extraction_statuses`, `test_partial_pdf_never_definitive_negative` | Fixed |
| 8 | Med | ingest.extract_document | One damaged page failed the whole PDF | No per-page error handling | Per-page try; damaged pages listed | same | Fixed |
| 9 | High | dates._build | "2026-03-04 99:99", "12:75", ":60" accepted | Time fields not validated | Hour/minute/second/offset ranges checked; time zones accepted, not converted | `test_rejected_dates` | Fixed |
| 10 | High | followup._patients | Report with invalid/ambiguous date sorted last, became "latest" value | Undated reports kept in order | Left out of follow-up order, listed in Exclusions | `test_invalid_dates_never_enter_followup_order` | Fixed |
| 11 | High | research.validate | Weighted "cohort" estimates computed for any label file | Sampling design assumed | Declared design; weights only for Accio's own sample; design sheet in key file | `test_weighted_only_with_known_design_and_hand_computed`, `test_design_and_inclusion_probabilities` | Fixed |
| 12 | Med | .github/workflows | No CI on pull requests; versions could drift | Triggers / no check | PR triggers, concurrency, version check, junit upload | `test_ci_runs_on_active_branch_and_pull_requests`, `test_versions_agree` | Fixed |
| 13 | Low | README, docs | README pointed to Accio-Setup-1.4.0.exe; v1.4 reports read as current | Not updated | README → 1.8.1 artifact; old reports marked historical | `test_versions_agree` | Fixed |
| 14 | — | research.grouped_cv | Patient leakage suspected | — | Verified: folds hold whole patients | `test_grouped_cv_has_no_patient_leakage` | Not reproducible |
| 15 | — | OCR | — | Not built in | Scanned pages reported "OCR required"; no OCR added (would add a dependency) | — | Requires design decision |
| 16 | Low | Measurements | "right 5 mm and left 3 mm" after "Bilateral MCA" | Sides after values | — | xfail reference case | Not fixed (known limitation) |

## B. Data integrity
End-to-end CLI run (8 rows: a duplicated report, ambiguous/invalid dates and timestamp, a report without MRN):
Study summary reads 8 analysed → 1 confirmed duplicate excluded → 7 in research analyses → 6 patients (the no-MRN
report is its own patient). The Exclusions sheet lists the duplicate (with the report it duplicates and the policy)
and the three reports left out of follow-up order because of their dates. Every report stays in Results.
`test_every_module_uses_the_same_cohort` checks, for each policy, that roll-up, cohort counts (patient and report
level), review sample, label matching and report totals give the same, hand-computed numbers.

## C. Statistics
* Sampling unit: patient (highest-ranked eligible report) when MRNs exist, else report; recorded in the key file
  with strata, eligible and sampled counts, inclusion probabilities, weights, seed, date and policy.
* Weighted estimates only for the declared "Accio stratified review sample (this run)". Hand-computed check:
  weights 1/1/2, lenient sensitivity 5/7 weighted vs 5/6 unweighted. Other designs: unweighted, labelled as
  describing the labelled cases only.
* Learned weights: patient-grouped 5-fold cross-validation (whole fit, including thresholds, repeated per fold);
  the final weights are fitted on all labels and are not described as validated.
* No clinical accuracy is claimed. No real labelled data were used.

## D. Extraction and chronology
Statuses: extracted, partially extracted (pages listed), no text, scanned (OCR required), password-protected,
unsupported, failed. Tested with PDFs: all readable, all scanned, readable then scanned page, blank page between
readable pages, one damaged page, password, corrupt, 300 pages. Dates: ISO, d/m/y with explicit order, Excel
serials, leap years, impossible dates and times, time zones; ambiguous values flagged in Auto mode.

## E. Tests and CI (actual results)
* Local (Linux, Python 3): `python -m pytest -q tests` → 168 passed, 1 xfailed, 0 failed, 0 skipped. Pyflakes clean.
* GitHub Actions run 49981661353 on b2c7b1d (Windows, Python 3.12): 169 collected, 168 passed, 1 xfailed; lint,
  version check, Accio.exe and installer build all succeeded; artifact *Accio-Windows* produced.
* GUI (Linux, virtual display): main window, Run options (policy choice), Expert labels (design choice, conflict
  count) and a full analysis through the GUI worker with pseudonymisation were exercised. Not tested: the GUI on
  Windows itself, installing the built installer, type checking (no type checker configured; the code base is not
  annotated enough for it to be useful).

## F. Release readiness
**Engineering release candidate / research testing candidate.** The data-handling defects found in this pass are
fixed and tested on synthetic data. Accio is **not clinically validated**: its accuracy must be measured on an
independent, expert-labelled sample before research use of its classifications.

Decisions for you:
1. Patient endpoint: the default stays "highest class across eligible reports" (unchanged meaning). Latest and
   earliest are now reported beside it; choosing another default would change research results.
2. OCR for scanned PDFs (would add an external engine such as Tesseract).
3. Merging into `main` and publishing 1.8.1.
