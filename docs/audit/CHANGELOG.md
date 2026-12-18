# Changelog

## 1.10.0 — Accio Web (local browser interface) and audit fixes
No new classification, sampling, weighting, labelling, reference, adjudication or learning rule. The desktop and web
programs give identical results on the same input (tested).
- **Accio Web**: a separate program (`Accio Web.exe`, own installer `Accio-Web-Setup-1.10.0.exe`). It runs a local
  server on 127.0.0.1 and opens the browser. Pages: Projects (create, open, rename, save, import, export, backups,
  restore), Import & Process (several files and folders, column mapping, progress, cancel), Explore Cohort (patient
  table, search, filter, sort, patient detail, evidence, timeline), Corrections, Research & Validation (complete
  workflow), Export & Reports, Test a Profile, Settings & Diagnostics.
- Security: one-time launch token, HttpOnly SameSite=Strict session, CSRF token, Host and Origin checks, size limits,
  upload type and content checks, safe paths, strict CSP, no external resources, no patient data in URLs, storage,
  logs or errors. See `docs/WEB_SECURITY.md`.
- Several inputs in one analysis, with source provenance (`Source input`) and duplicates detected across inputs.
- Manual corrections as a separate, attributed overlay (original kept; reviewer, time, reason, profile digest);
  withdrawals; corrected view and export; never used for learning, validation or the reference standard.
- Timelines: existing lesion matching kept; each series states how it was matched (uncertain matches flagged); the
  existing Increased / Decreased / Stable labels show their margin and a disclaimer.
- Project format 2: sections `sources`, `runs`, `corrections`, `audit`, a project ID, unknown sections preserved,
  automatic backups (5 kept), atomic save. A newer format is never overwritten, and files with 1.10-only data
  cannot be opened and overwritten by 1.9.
- Audit fixes: stale adjudication ID cleared when reviewers change (M1); all service failures typed (M2); research
  state transitions moved from the window into services (M3); and the low findings (error messages show review
  codes only, `label_file_meta` behaviour restored, warning kept on refused labels, and others).
- Tests: web API, research workflow and desktop/web equivalence, frontend components (vitest), browser end-to-end
  (Playwright, real server), launcher self-test, performance up to 10 000 patients.

## 1.9.0 — product functionality and end-to-end delivery
No new algorithm, estimator or methodology change. Found by running the whole workflow through the real window on a
synthetic demonstration project (`demo/e2e_workflow.py`, report in `docs/audit/E2E_TEST_REPORT_1.9.md`).
- Folder input: optional patient folders (one subfolder per patient = MRN, asked when the folder has subfolders)
  and the report date from a year-first date at the start of the file name; ambiguous names are never guessed.
  Run info states where patient and date came from. CLI: `--patient-folders`.
- Run summary on screen (read / failed / analysed / patients / to check) and saved in the project.
- Projects: New, Save (in place), Save as; the run details (duplicate policy) and summary are saved and restored;
  a warning when the active profile differs from the project's.
- GUI organised as Projects, Import & Process, Explore Cohort, Research & Validation, Export & Reports, Test a
  profile. Explore shows the source file/row. Clearer κ label (Accio vs reference).
- Fixed: OSError while the export journal was written escaped un-handled (now rolled back and reported);
  validation buttons clipped off-screen; page title pushed down on pages without header buttons; icons broken
  when a second window was created in the same process.
- Self-test: the bundled demo project end to end (import, analysis, export, project round trip). Windows CI runs
  the end-to-end GUI workflow.

## 1.8.8 — research integrity corrective release (not released; 2026-12-18)
Report: docs/audit/RESEARCH_INTEGRITY_1.8.8.md (evidence: docs/audit/evidence_1.8.8). Fixes F1–F14 of the independent 1.8.7 audit.
* **F1.** Row check code per review row and reviewer copy; Review ID and code must match on every row (`_check_row_integrity`). Pre-1.8.8 coded packages are refused (re-export).
* **F5.** `accio/transact.py`: protected transaction folder, journal without patient identifiers, states prepared → done, rollback, start-up recovery (`list_incomplete`, `recover`), previous files kept, clean-up failures reported. Key files in a separate keys folder with location warnings.
* **F2.** `export_review(reviewers=[...])`: one workbook per reviewer, copy ID, own row checks, "Reviewer copies" in the key and the mapping digest. `duplicate_submission` refuses the same file, copy or reviewer.
* **F3.** `accio/reference.py`: Q4 rules, reference table with the source of each final label, `reference_states` (explicit choice, never a silent substitute), adjudication manifest and all-or-nothing `import_adjudication`. Validation report names the reference.
* **F6.** `collect_label_states(strict=True)` for coded workbooks (1/0/I only); `label_vocabulary` confirmation for legacy files.
* **F7/F8/F10.** Reviewer redaction on by default; `review_privacy_items` / `check_privacy_review`: every flagged passage redacted, edited or kept with a reason before export; audit record in the key file. Rule fixes (record numbers, M.R.N., PO box, e-mail order, phone patterns).
* **F4.** `kappa_interval_status`, `weighted_interval_status`: "Not estimable: reason" for degenerate or uninformative intervals. Estimates and the 1.8.3 method unchanged.
* **F9.** Learned-profile provenance (salted patient hashes, label source, design, configuration); validation on training patients refused; old learned profiles reported as unverified.
* **F11–F14.** Locked-file message names the file; `--self-test`, frozen and installed self-test plus silent install/uninstall in CI, PyInstaller pinned; adjudication written transactionally with notes scanned; random recorded seed per draw.

## 1.8.7 — research integrity and reviewer workflow (release candidate, not released; 2026-12-17)
Report: docs/audit/RESEARCH_INTEGRITY_1.8.7.md. Reviewer and privacy guide: docs/REVIEWER_GUIDE.md.
* **M6.** `export_review` writes both files to a temporary folder beside the destination, then re-reads them and checks them as a pair: Design ID, cohort fingerprint, recomputed mapping digest and unit count.
  * Publishing uses `os.replace`, one file after the other.
  * A file is never replaced without `overwrite=True`; the GUI asks.
  * A publishing failure rolls back, and previous files are restored. `ReviewExportIncomplete` names the recovery folder if even the rollback fails.
  * Write and disk errors become `ReviewExportError`.
* **Second reviewer.** `collect_label_states` and `translate_states` verify reviewer 2 against the same key and design. `rater_agreement` gives:
  * five states and a full table;
  * 3-category and binary agreement and kappa, with denominators;
  * Wilson and bootstrap CIs;
  * positive/negative agreement and prevalence/bias indices, with notes.

  `export_adjudication` writes codes only and resolves nothing. The GUI adds a "Disagreements for adjudication…" button.
* **M3.** Indeterminate, missing and invalid answers are counted separately in `verify_design`/`provenance` info, `validate` ("label counts", warnings), the weighting notes (per stratum), the validation workbook and the GUI. The 1.8.3 weighting rule is unchanged.
* **M5.**
  * New redaction rules: labelled IDs of any length, dates of birth, street addresses, ZIP codes, and the record's own identifiers and name fields.
  * A review mode keeps dates.
  * `privacy_scan` flags possible identifiers, listed in the key file's "Privacy review" sheet; the GUI shows a privacy review before export.
  * The reviewer workbook's About sheet states the privacy status.
  * Nothing is certified de-identified.
* **Legacy path.** `translate_labels` is a deprecated wrapper. Codes are translated only via `translate_verified` with the workbook's provenance; no MRN fallback.
* **Windows fix.** Read-only workbooks are now always closed (`read_design`, the pair check, the GUI label reader). An open handle blocked publishing on Windows.
* **Tests.** The 1.8.5 test that used unverified translation now uses the verified path. The GUI test harness answers the new privacy confirmation.

## 1.8.6 — targeted integrity corrections (release candidate, not released; 2026-12-17)
Fixes exactly three findings of docs/audit/INDEPENDENT_AUDIT_1.8.5.md. Corrective report: docs/audit/CORRECTIVE_AUDIT_1.8.6.md.
* **H1.** Key file and reviewer workbook must belong together.
  * A SHA-256 "Mapping digest" over the Design ID, cohort fingerprint, unit and code→ID mapping is written to both files.
  * `translate_verified` refuses the import (KeyMismatchError), translating nothing, when:
    * either file has missing or edited provenance;
    * the key is from another design or cohort;
    * the digests differ;
    * the workbook has duplicate, unknown or missing review IDs;
    * a label is for a non-code ID.
  * In the GUI a coded workbook needs its key. A refused import changes no labels or results and saves nothing.
  * The digest is unkeyed. It detects accidental mismatch, not deliberate tampering of both files.
* **M1.** The GUI catches ReviewExportError and shows the reason and what to do. There is no success message and nothing is opened. Other exceptions still reach the log.
* **M2.** `sampling_design` stores a "Design digest". `export_review` refuses:
  * a design changed after sampling (ID, unit, policy, strata, sampled list);
  * a sample that is not exactly the design's units;
  * duplicate units or reports.

  It no longer mutates the caller's design.
* `translate_labels` is kept only for compatibility. It is marked unverified and is no longer used by the GUI.
* Workbooks and keys exported by the 1.8.5 release candidate (codes, no mapping digest) are refused; re-export them. Legacy MRN-based (1.8.4) pairs still load.

## 1.8.5 — reference-standard protocol, privacy and export safeguards (release candidate, not released; 2026-12-17)
* Reviewer workbook: Protocol sheet (review_protocol); label columns accept 1 / 0 / I.
* research.collect_labels counts indeterminate labels separately (never negative); `"8": "indeterminate"` is now indeterminate, not unrecognised.
* Pseudonymous review codes (RV-0001, RV-0001-02) by default. Crosswalk sheet in the key file; read_design reads it, and translate_labels maps codes back. Unknown codes stay unmatched. MRN, accession and file names are not in the reviewer workbook; pseudonymous=False keeps 1.8.4 IDs.
* First/last valid report dates come from date_key (chronological). Ambiguous, invalid and missing dates are counted and excluded from the endpoints. Report order uses the same key.
* export_review raises ReviewExportError for a patient-level sample when any of these holds:
  * no design;
  * no results;
  * no or invalid policy;
  * the policy differs from the design's;
  * the cohort fingerprint differs;
  * a sampled report is not in the eligible cohort.

  Report-level export is unchanged.
* GUI: passes profile and de-identification option, translates codes on Load labels, shows indeterminate count, explains refusals. **[Correction 2026-12-17: this was not true in 1.8.5 — the GUI did not catch ReviewExportError (audit finding M1). Fixed in 1.8.6.]**
* Not changed: classification, scoring, thresholds, rules, extraction, duplicate detection, highest-class endpoint, 1.8.3 weighting, 1.8.4 grouping.

## 1.8.4 — longitudinal patient-level reference standard (release candidate, not released; 2026-12-17)
* export_review(sample, path, design, results, policy): patient-level samples list all eligible reports per patient (Reports sheet, date order) and take one patient-level label per patient (Patient labels sheet); report annotations optional and never used as labels (label_column_problem).
* Key file: Accio's stratum report and number of reports shown; design: review format.
* Tests: test_longitudinal_184.py (8). See LONGITUDINAL_REFERENCE_STANDARD_AUDIT_1.8.4.md.

## 1.8.3 — patient-level weighting correction and nonresponse (branch commit, not released; 2026-12-17)
* cohort_counts / sampling_weighted take the sampling unit explicitly ('patient' or 'report'); Review ID never implies a unit; the unit comes from the verified design. Recorded stratum counts are cross-checked.
* Design weights = eligible / sampled per stratum, only when every sampled unit is labelled; otherwise withheld. Nonresponse-adjusted weighting is a separate, explicit method with bounds.
* Validation sheet: eligible reports and patient units, per-stratum sampled / labelled / missing, weighting performed, method and assumptions.
* Tests: test_weighting_183.py (13, hand-calculated). See FINAL_STATISTICAL_WEIGHTING_AUDIT_1.8.3.md.

## 1.8.2 — cohort consistency and validation provenance (branch commit, not released; 2026-12-17)
* Selected eligibility policy passed explicitly to class_paths, measurement_followup, finding_followup, timeline, undated_in_followup and followup._patients (policy is now a required argument).
* Review ID per unit (no-MRN reports keep their own stable ID); Design ID and cohort fingerprint in the review sample and key file; verify_design gates weighted estimates; unmatched labels and unlabelled sampled cases reported.
* Tests: test_patch_182.py (13). See FINAL_RELEASE_AUDIT_1.8.2.md.

## 1.8.1 — second-pass audit (branch commit, not released; 2026-12-17)
* Shared eligibility policy (`accio/eligibility.py`) used by patient roll-up, follow-up, Study summary, cohort counts, review sample, label matching, weighted validation, inter-rater agreement and learned weights; Exclusions sheet with provenance; earliest/latest report class beside the highest.
* Unicode-safe duplicate text comparison; identical file under different MRNs is a flag.
* Partial PDF extraction: page-level status, never a definitive negative, excluded from research analyses by default.
* Strict time validation (hour, minute, second, time-zone offset); undated reports out of follow-up order.
* Sampling design recorded with the review sample; declared design for labels; weighted estimates only for Accio's own sample; label conflicts left out.
* CI on pull requests, version check, test-result upload. Historical reports marked as historical.

## 1.8.0 — audit, repair and validation (branch commit, not released; 2026-12-17)
* Data integrity: missing MRN never merges patients; duplicates marked by default with confirmed/flag rules; explicit date format with ambiguous/invalid statuses; unreadable documents listed as not analysed.
* NLP context: other-person scope, "cannot exclude" scope, unambiguous fuzzy matching, nested terms kept as evidence (0 points).
* Statistics: patient-level review sample, small-n warnings, patient-grouped cross-validation for learned weights.
* Measurements: per-value evidence sheet; part sizes ("4 mm neck") no longer taken as the lesion size; reference set.
* Privacy: opt-in pseudonymisation with separate linkage key; privacy rows in Run info.
* CLI shares the GUI pipeline (`--date-order`, `--duplicates mark`, `--pseudonymize`). CI runs pyflakes and pytest (122 passed, 1 expected failure). See AUDIT_REBUILD_1.8.md.

## 1.7.0 — follow each aneurysm by location (2026-12-17)
* Measurements can have `locations` (label → terms) and `midline` labels. Each value is linked to the location in the same clause, else the nearest in the sentence, else the previous sentence; side from left/right/L/R/bilateral before or after the artery. Pronoun follow-on sentences ("It measures 5 mm") are measured.
* List style ("right MCA 6 mm; ACOM 3 mm") supported; sizes of other findings at the same artery ("MCA infarct 20 mm") are not taken.
* Follow-up: one row per patient × measurement × location, "New after first report", notes when a report without location / side was merged into the patient's only matching aneurysm.
* Intracranial aneurysm example profile: 11 locations, minimum real change 1 mm. Profile editor keeps location lists when saving.
* 4 new tests (76 total).

## 1.6.0 — follow-up over time, duplicates, several profiles (2026-12-17)
* New `followup.py`: duplicate detection within each patient (exact text, same accession = earlier version, same-day containment) with Remove / Mark / Keep; follow-up per patient in date order: measurement trend (Increased / Decreased / Stable / Fluctuating; stable margin % or per-measurement minimum change), finding status (New / Resolved / Persistent), timeline, class path.
* Patients are grouped by normalised MRN (spaces and leading zeros ignored); marked duplicates are not counted twice.
* Measurements: counts before the word ("5 microbleeds", "two aneurysms"), earlier values ("previously 25 mm") ignored, optional `min_change`.
* New sheets: Study summary (flow, characteristics by class, methods text), Follow-up, Follow-up findings, Timeline, Duplicates removed, Profiles compared.
* Several profiles per run; de-identified export (`deid.py`); term suggestions from labelled examples (`suggest.py`); profile `sections` switch for non-radiology text; 4 new example profiles.
* Run options dialog; command line gains --duplicates, --no-followup, --stable-pct, --deid, --also-profile.
* 10 new tests (72 total).

## 1.5.0 — column mapping and measurements (2026-12-15)
* Mapping screen rebuilt: one card per column (header, letter, fill %, kind, examples, role dropdown, "Also search" and "Keep in export" checkboxes) above a 50-row sheet preview with clickable headers; double-click a cell for its full text. Read on a background thread (the window no longer freezes).
* Header row detection and choice (or none); Exam / study name role; date-range and exam-name filters (counts of excluded rows in Run info); pre-run warnings; column search; mapping remembered per sheet layout (last 30).
* Several text columns searched together (extra ones added under their own heading, so an IMPRESSION column counts as the impression section).
* Measurements in profiles (unit conversion mm/cm, ml, %; nearest number within 40 characters; negated mentions skipped) as extra Results columns; editable in the profile editor.
* New example profile "Intracranial aneurysm (example)"; command line gains --also-text, --keep, --header-row, --exam-col, --date-from, --date-to, --exam-contains.
* 6 new tests (62 total).

## 1.4.1 — large spreadsheets (2026-12-15)
### Fixed: app closed without a message on large Excel files
* Cause: the Excel export built the whole workbook in memory (≈3.5 GB for 50,000 reports), so Windows ended the app. The windowed app had no console, so the error was never shown.
* Export now streams rows to disk (openpyxl write-only): peak memory for 50,000 reports drops from 3,461 MB to about 560 MB. The sheets, colours, filters, chart and highlighted text are unchanged.
* Sheets are read row by row instead of loaded whole; the saved session is written one result at a time.
* Out-of-memory now shows a clear message instead of closing.
* Crash log: errors and hard crashes go to `%LOCALAPPDATA%\Accio\accio.log`.

## 1.4.0 — engineering audit (2026-12-14)
### Validation corrected for the stratified sample
* Each labelled case is weighted by cohort count / labelled count of its Accio class (inverse-probability weighting). Sensitivity, specificity, PPV and NPV are estimated for the whole cohort, with stratified-bootstrap 95 % CIs (1,000 resamples, seed 2026).
* Validate page: "Correct for sampling" switch (on by default); the confusion matrix shows estimated cohort counts.
* Validation workbook: raw and corrected tables, class weights, and a methods sentence. 5 new tests, including the worked example (sensitivity 97 % uncorrected vs 57 % corrected).
### All-in-one installer
* `Accio-Setup.exe` bundles Python and every package; no separate Python install.
### Fixed: data integrity and privacy
* RTF reports were read as empty text (B12). UTF-16 files were read as garbage (B11). CSV cells were split at Unicode line separators (B13).
* One control character in a report crashed the whole Excel export (B09). Long reports are now visibly marked as truncated (B10).
* The autosave moved out of `Documents` (often cloud-synced) to `%LOCALAPPDATA%\Accio`, with a "Remember last session" switch (S1).
* The review sample no longer contains Accio's answers; the key is written to a separate file (B26).
### Fixed: matching accuracy
* Invisible characters (zero-width, soft hyphen, BOM, bidi marks), Unicode dashes, NBSP, CR-only line endings and full-width punctuation no longer hide findings or headers. The original text and highlight positions are unchanged (B01–B04).
* "?" in a URL or in an earlier question no longer halves a finding's points (B05).
* Negation no longer runs past "and there is …" (B06).
### Fixed: statistics
* Validation by MRN counts each patient once, using their best report (B15). The same applies to inter-rater κ (B17).
* `001234` now matches `1234` (B16). Text dates sort chronologically (B18). Conflicting labels are reported and left out (B24).
### Performance
* Batch analysis is 33 % faster, a huge single report is 13× faster, and Excel export is 19× faster (B07, B08).
### Usability
* Keyboard shortcuts; Enter opens a report; Ctrl+C copies MRNs; sort toggles (B23).
* The CLI writes provenance (input SHA-256, mapping) (B25).
### Tests and docs
* 23 → 55 tests, including a property-based Unicode integrity test.
* `docs/audit/`: 10 audit documents.

## 1.3.0
Projects and autosave, learned weights, inter-rater κ, typo tolerance, temporal change, Inno Setup installer and CI.
## 1.2.0
Audit fixes (pseudo-negation, family history, graded certainty, formula injection, thread safety), Validate page, patient roll-up, provenance.
## 1.1.0
Percival design, column mapping, icons, signature, Windows installer.
