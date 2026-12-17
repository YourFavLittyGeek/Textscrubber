# Accio 1.8.0 — Audit, repair and validation report

Branch `claude/accio-audit-rebuild`, started from `claude/festive-euler-l0h68q` at 36daf3f (v1.7.0). The original
branch and `main` were not changed. Nothing was merged or released.

## 1. Baseline (v1.7.0)
* Python desktop app (customtkinter), offline, rule-based. Modules: gui 2301 lines, engine 731, export 583, ingest 393,
  research 402, followup 315, cli 70, deid 79, suggest 72, project 45.
* Tests: 76 in the repository, but CI ran `unittest discover`, which collected only 55 (pytest-style tests were never
  run in CI). No lint, no dev requirements, no pinned versions. README header said v1.2.

## 2. Verified defects (each reproduced before fixing) and status
| # | Area | Defect | Status |
|---|------|--------|--------|
| 1 | Identity | Reports with an empty MRN were grouped as one patient ("") — merged in duplicates, follow-up, rollup, validation | Fixed: `patient_key` — no MRN ⇒ own unit |
| 2 | Duplicates | Same text on a *different date* removed as duplicate (lost follow-up visit) | Fixed: flagged only |
| 3 | Duplicates | Default was Remove; non-confirmed matches could be removed | Fixed: default Mark; Remove only touches confirmed rules |
| 4 | Duplicates | Same accession with different MRNs treated as one report | Fixed: flagged as conflict |
| 5 | Dates | 04/03/2026 silently read one way; 31/02 accepted; Excel serials not converted | Fixed: `dates.py`, explicit format, statuses |
| 6 | Extraction | Error text of unreadable/scanned/locked files was analysed and classified Unlikely | Fixed: *Not analysed* sheet, flow count |
| 7 | NLP | "Father had CAA; patient has cSS" — cSS attributed to father | Fixed (clause scope, patient re-named) |
| 8 | NLP | "Cannot exclude" in one clause turned other negated findings in the sentence uncertain | Fixed |
| 9 | NLP | Fuzzy match could pick a concept when two were equally close | Fixed: ambiguous ⇒ no match |
| 10 | NLP | Nested term of another concept silently dropped | Fixed: kept as evidence, 0 points (score unchanged) |
| 11 | Statistics | Review sample drew reports while MRN validation is patient-level (wrong stratum/weights) | Fixed: patient unit by default |
| 12 | Statistics | Learned weights: fitted and thresholded on the same data, no held-out estimate | Fixed: patient-grouped 5-fold CV reported |
| 13 | Measurements | "1.2 cm aneurysm with a 4 mm neck" gave 4 mm | Fixed |
| 14 | GUI | Column-mapper worker thread read Tk state (fails "main thread is not in main loop") | Fixed |
| 15 | CI | 21 tests never executed in CI | Fixed: pytest + pyflakes |

## 3. Rebuild
* New `accio/dates.py` (parsing, format detection, statuses) and `accio/pipeline.py` (`prepare_reports`: read →
  normalise dates → filters → duplicates), shared by GUI and command line so both behave the same.
* `ingest.extract_document` returns (text, status, detail); `read_folder` adds *File SHA-256* and *Extraction status*.
* `followup.find_duplicates` rewritten as explicit rules with CONFIRMED and FLAG outcomes.
* Measurement evidence (`Result.measure_evidence`, *Measurement evidence* sheet).
* Privacy: `deid.pseudonymize_results` (opt-in, separate linkage key file), `deid.privacy_check` (rows in Run info).
* GUI: date-format choice and warnings on the column screen; pseudonymise option; patient-level review sample;
  cross-validation shown after learning weights. The GUI module was **not** split: a large refactor of 2,300 lines
  without GUI tests would add more risk than it removes. Recommended as a separate, reviewed step.
* Packaging: `requirements-dev.txt`, `requirements-lock.txt` (constraints used by CI), CI runs pyflakes + pytest,
  version 1.8.0 in `accio/__init__.py` and `installer.iss`.

## 4. Scientific validity — what changed and what did not
* **Scoring and classification rules are unchanged** (weights, thresholds, context factors). Changes that affect
  results are corrections of input handling: which reports belong to which patient, which are duplicates, which
  documents are analysed, which dates are trusted. Those are listed in §2 and announced in the README.
* Review sampling unit is now the patient when MRNs exist, matching MRN-level validation; report-level sampling is
  still available (`unit="report"`) for accession labels. The sampling weights now describe the unit that was drawn.
* Labels such as "indeterminate", "excluded", "not reviewed" or blank are never treated as negative (tested).
* Validation output states the unit of analysis and warns when a proportion rests on fewer than 30 cases.
* Learned weights report cross-validated sensitivity/specificity with all of a patient's reports in one fold; the
  in-sample thresholds are labelled as fitted on the same data. The learned profile is saved as a new profile only.
* **No accuracy figures are claimed.** No clinical labelled data were available in this work; every number in tests
  comes from synthetic examples. Accio's performance on real reports must be measured with the Validate page on a
  separate, expert-labelled sample.

### Measurement reference set (synthetic, `tests/reference/measurements_aneurysm.json`)
12 sentences, exact match on value **and** location: **11 / 12 correct**. The failing case is kept and reported as
an expected failure: "Bilateral MCA aneurysms, right 5 mm and left 3 mm" (sides written after the values are not
split; gives one "Bilateral MCA" 5 mm). This set is small and written by the developer; it checks the rules, it is
not an accuracy estimate.

## 5. Test report (executed, this environment: Linux, Python 3.x, `python -m pytest -q tests`)
* Result: **122 passed, 1 expected failure (the known measurement limitation), 0 failed**.
* `python -m pyflakes accio`: no findings.
* GUI smoke check under a virtual display: column mapper (date-format choice, warnings) and Run options
  (pseudonymise option) open and render; screenshots inspected.
* New test files: `test_data_integrity.py` (dates, extraction statuses, file duplicates), `test_statistics.py`,
  `test_measurement_reference.py`, `test_privacy.py`; duplicate scenarios in `test_followup.py`.
* The Windows build (installer) runs in GitHub Actions on push; its result is reported separately, not assumed.

## 6. Not done / needs your decision
* Splitting `gui.py` into modules (see §3).
* Sides written after values in lists (reference case above).
* De-identification remains rule-based and cannot be guaranteed complete; Accio makes no compliance claim.
* Merging into `main` or publishing a release: requires your approval.
