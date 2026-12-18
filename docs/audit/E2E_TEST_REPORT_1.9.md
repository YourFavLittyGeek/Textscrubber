# Accio 1.9.0 — End-to-end test report

**Starting point:** the 1.8.8 release candidate (commit `4d6eb4e`).
**Work branch:** `claude/accio-1.9-functional`.
**Data:** synthetic only. Everything comes from `demo/Accio demo project`, built by `demo/make_demo_project.py`.

## How the test was run
`demo/e2e_workflow.py` opens the real Accio window (under a virtual display on Linux; Windows CI runs it on a real desktop).
It then calls the same methods the buttons call, in the order a coordinator uses them.

The script answers file dialogs and message boxes and logs each answer. Nothing else is simulated:
- reading the files, mapping columns, the analysis and the Excel export are the application's own code;
- so are projects, the privacy review dialog, both reviewer workbooks, the labels and key verification, adjudication, the reference choice, the validation report and learned weights;
- a restart in a new process and an export interrupted by a simulated disk failure are also exercised.

Expected results come from `expected_results.csv`, written when the data were generated, not from Accio's own output.

The full log is in `e2e_1.9/e2e_log.json`, with screenshots in `e2e_1.9/`.
- Re-run: `python demo/e2e_workflow.py OUTPUT_FOLDER`. It exits 0 only when every step works.
- The same checks run without a window in `Accio.exe --self-test`.

**Demonstration project.** The demo has 160 invented patients and 474 reports:
- `reports_main.xlsx`: 100 patients, 302 rows.
- `reports_extra.csv`: 30 patients, day-first dates.
- `report_files/`: 30 patients in one subfolder each; .txt, .docx, .rtf and .pdf files.

Deliberate problems are built in:
- an exact duplicate row, and an identical file under a second name;
- a missing MRN, a blank report, an impossible date (31/02/2021) and a size written without a number;
- a corrupt PDF, a scanned PDF with no text, an empty file, an unsupported .doc, and a file outside any patient folder;
- invented names, phone numbers and a date of birth, for the privacy review;
- negation, uncertainty, treated aneurysms in the history, and growing versus stable aneurysms over 1 to 5 reports.

## Result: 36 of 36 steps working (after the fixes below)

| Workflow | Test | Expected | Actual | Status |
|---|---|---|---|---|
| Startup | start the application with no settings | main window, no error dialogs | window 'Accio', pages ['Projects', 'Import & Process', 'Explore Cohort', 'Research & Validation', 'Export & Reports', 'Test a profile'] | Working |
| Import & Process | choose the aneurysm example profile | profile active | active profile: Intracranial aneurysm (example) | Working |
| Import & Process | open reports_main.xlsx; column mapper guesses the columns | MRN=Patient MRN, Report text=Report text, Accession=Accession No, Report date=Exam date | {'MRN': 'Patient MRN', 'Report text': 'Report text', 'Accession': 'Accession No', 'Report date': 'Exam date', 'Exam': 'Exam'} | Working |
| Import & Process | run summary on screen | reports read, analysed, patients, failed and what to check | READ          302  rows / documents in the input /                 1  empty report text (skipped) / ANALYSED      301  reports · 100 patients · Likely 92 · Possible 30 ·  | Working |
| Import & Process | run analysis on the spreadsheet (302 rows) | finishes; blank row counted as empty; results listed and Excel written | finished=True in 18.9s; 301 results; excel exists=True; status='Done — 301 reports in 17.8 s · Excel results saved to /tmp/claude-0/s/999575072757/scratchpad/e2e/results  | Working |
| Import & Process | classification against expected findings (spreadsheet) | every unambiguous positive Likely, negatives Unlikely, uncertain Possible | 297 correct, 0 differ; first: [] | Working |
| Import & Process | duplicate row and missing MRN are flagged | the exact duplicate row is marked; the report without MRN is kept, ungrouped | duplicate-check marks: Counter({'Identical text in a different patient (template?; not removed): row 36': 5, 'Identical text in a different patient (template?; not remove | Working |
| Import & Process | impossible date 31/02/2021 | kept, date flagged unreadable | [('31/02/2021', 'invalid')] | Working |
| Import & Process | aneurysm with invalid size 'a mm' | positive, size empty | [('Likely', {})] | Working |
| Explore Cohort | search MRN D1005 | only D1005 reports listed | 2 rows: ['D1005', 'D1005'] | Working |
| Explore Cohort | filter Likely | only Likely rows | 92 rows, classes Counter({'Likely': 92}) | Working |
| Explore Cohort | open a report (double-click) | report viewer window with highlighted text | 1 new window(s): ['Accio v1.9 – D1001'] | Working |
| Projects | save project, clear, reopen | same results after reopening | saved=True; before=301, after reopen=301; tree rows=301 | Working |
| Export & Reports | Excel results workbook | results, patients/follow-up, not-analysed and run-info sheets; MRN kept | sheets: ['Summary', 'Study summary', 'Patients', 'Follow-up', 'Follow-up findings', 'Timeline', 'Results', 'Evidence', 'Measurement evidence', 'Exclusions', 'Run info', ' | Working |
| Explore Cohort | patient grouping (Patients sheet) | 100 patients + 1 report without MRN kept apart | 100 patients; other rows ['(no MRN) reports_main.xlsx row 300'] | Working |
| Explore Cohort | longitudinal size trend per aneurysm | 10 growing = Increased, 14 stable = Stable | growing wrong: []; stable wrong: [] | Working |
| Import & Process | open reports_extra.csv | MRN, Report, Accession, Date guessed | {'MRN': 'MRN', 'Report text': 'Report', 'Accession': 'Accession', 'Report date': 'Date'} | Working |
| Import & Process | CSV dd/mm/yyyy dates read as day-first for the whole column | every date equals the expected ISO date | finished=True; 83 results; wrong dates: [] (0) | Working |
| Import & Process | classification (CSV) | matches expected | 83 correct, 0 differ; [] | Working |
| Import & Process | folder run summary lists the failed files | FAILED 4 with their reasons | READ           94  rows / documents in the input / FAILED          4  documents could not be read (listed in 'Not analysed'): /                 1    extraction failed (no | Working |
| Import & Process | folder: documents in .txt/.docx/.rtf/.pdf + 4 broken files | all readable formats analysed; corrupt, scanned, empty, unsupported listed as not analysed | finished=True; 90 analysed; not-analysed sheet ['Not analysed']: [('D1160/2023-05-01 CTA head corrupt.pdf', 'extraction failed (not analysed)'), ('D1160/2023-06-01 CTA he | Working |
| Import & Process | folder: patient and date for each document (one subfolder per patient, date in file name) | MRN = patient folder, date from file name, so reports group into patients and timelines | 89 of 90 have an MRN; 88 have a date | Working |
| Import & Process | classification (documents) | matches expected | 89 correct, 0 differ; [] | Working |
| Research & Validation | create a review sample for two named reviewers | privacy review lists flagged passages, refuses undecided ones; one workbook per reviewer; key in keys folder | privacy passages=48, refusal='48 passage(s) still need a decision (Edit needs the replacement, Keep '; workbooks=['Accio review sample - Dr A.xlsx', 'Accio review sample  | Working |
| Research & Validation | load reviewer 1 labels with the key file | labels verified; sensitivity/specificity shown; reference = reviewer 1 (single) | loaded=True; reference={'Reference standard': 'Reviewer 1 labels (single reviewer; no second review)'}; errors=[] | Working |
| Research & Validation | load the SAME workbook as second reviewer | refused | [('showerror', "Accio v1.9 The second reviewer's labels were NOT compared; nothing was changed.\n\nThe same file was chosen for both reviewers (identical contents). A sec | Working |
| Research & Validation | load reviewer 2 (4 deliberate disagreements) | agreement and kappa shown; 4 disagreements; reference NOT chosen yet | disagreements=4; kappa=None; reference={'Reference standard': 'NOT CHOSEN - choose it (Reference standard…) before saving the validation report'} | Working |
| Research & Validation | save validation before choosing a reference | refused, nothing written | file written=False; msg=[('showerror', 'Accio v1.9 The validation report was NOT saved.\n\nTwo reviewers are loaded: choose the reference standard first (Reference standa | Working |
| Research & Validation | adjudication workbook out and back | 4 units listed; import verified | rows=4; adjudication imported=True; msg=[('showinfo', "Accio v1.9 Adjudication 20261218-4DF82D09 imported and verified: 4 unit(s) decided, 0 left unresolved (not counted  | Working |
| Research & Validation | choose the adjudicated reference | validation recomputed against adjudicated labels | reference=Adjudicated reference (agreed labels + adjudicated disagreements) | Working |
| Export & Reports | save the validation report | workbook with metrics, reference standard, provenance | written=True; sheets=['Validation', 'Score cut-offs', 'Inter-rater', 'Reference standard', 'Disagreements'] | Working |
| Research & Validation | results text shown in the app | sensitivity, specificity, PPV, kappa, reference disclosed | Sensitivity=100% 95% CI 90%–100%; Specificity=100% 95% CI 94%–100%; PPV=100% 95% CI 90%–100%; NPV=100% 95% CI 94%–100%; Kappa=1.00  | Working |
| Research & Validation | learn weights from the adjudicated labels | new profile saved, original unchanged | profiles before=7, after=8; msg=['Accio v1.9 Saved a new profile “Intracranial aneurysm (example) (learned)” from 93 labelled reports (34 positive).\n\nAneurysm: +5 → +5\ | Working |
| Test a profile | paste one report and analyse | classification pill and highlighted evidence | Likely · 7.5 | Working |
| Projects | close and start the application again (new process) | last session restored (results) | results after restart=301 (before 301) | Working |
| Export & Reports | export interrupted half-way (simulated failure while publishing) | clear error; no key file left beside the reviewer files; recovery offered at start-up | msg=[('showerror', 'Accio v1.9 The review sample was NOT created (no file was written).\n\nReason: The export failed (OSError: simulated power loss); it was undone, nothi | Working |

## Status by workflow

| Workflow | Status | Notes |
|---|---|---|
| Installation and startup | Partially working | Starts cleanly from source (Linux and the Windows CI runner). The Windows executable and installer have **not run yet**: CI needs a push. |
| Project creation and reopening | Working | New, Open, Save, Save as. The last session is restored after a restart. Run details now travel with the project (fixed). |
| File import | Working | Excel, CSV (day-first dates), folders of .txt/.docx/.rtf/.pdf. Failures are listed with their reason. |
| Processing and extraction | Working | 469 of 469 checked reports classified as expected. Sizes and locations extracted. An invalid size stays empty. |
| Patient grouping and timelines | Working | Spreadsheet: 100 of 100 patients; the report without an MRN is kept apart. Folder: fixed (was **Broken**). Growing and stable trends 24 of 24 correct. Timelines are shown in Excel, not in the window. |
| Search and filtering | Working | MRN, accession or concept search; class filter; source column added. |
| Manual correction of findings | **Missing** | No way in the window to override a classification or a measurement. See remaining defects, D1. |
| Eligibility and cohort selection | Working (limited) | Duplicate policy, date range and exam filters (column mapper), exclusions sheet. No in-window cohort builder beyond these. |
| Sampling and validation | Working | Stratified blinded sample, weighting, CIs, "not estimable" handling. |
| Reviewer workflow and adjudication | Working | Two named reviewers, privacy review (48 flagged passages; undecided ones refused), same-file refusal, adjudication round trip, explicit reference standard. |
| Statistics and reporting | Working | Validation report with the reference standard and the inter-rater sheet; methods paragraph. |
| Export and recovery | Working | Excel results; transactional review export. A failure during the export is now undone and explained (was a **crash**). |

## Defects found by this test and fixed

The status shown is the one before the fix.

| # | Priority | Status before | Defect | Fix | Regression test |
|---|---|---|---|---|---|
| 1 | Data loss / crash | Broken | A disk or permission error while the export journal was written escaped as a raw exception, with no message. | Rolled back and reported as a clear "not created" message. | `test_workflow_19::test_review_export_disk_failure_is_reported_not_raised`; e2e "export interrupted" |
| 2 | Patient grouping | Broken | Folder input had no MRN and no date for any document, so no patient-level results, timelines or patient sample were possible. | Optional patient folders (asked, never assumed). The date comes from a year-first file name; ambiguous names are not guessed. Stated in Run info and on screen. | `test_folder_patients_only_when_confirmed`, `test_date_from_name_reads_only_unambiguous_dates`, `test_prepare_reports_states_patient_source`; e2e folder steps |
| 3 | Misleading results | Broken | Reopening a project lost the run details. Research analyses silently fell back to the default duplicate policy. | Run info and run summary are saved in the project and restored. A warning is shown if the active profile differs. | `test_project_save_reopen_keeps_run_details` |
| 4 | Broken GUI | Broken | The validation page's "Load adjudication", "Reference standard" and "Learn weights" buttons were off-screen, and "Disagreements…" was clipped, at the default window size. | Moved to their own Step 3 row. | e2e screenshots; `test_gui_is_organised_around_the_workflow` |
| 5 | Confusing workflow | Partially working | After a run the user saw only class counts: not what failed, what was skipped, how many patients, or what to check. | "Last run" summary: READ / FAILED / ANALYSED / CHECK. | `test_run_summary_lists_failures_and_checks`; e2e "run summary" |
| 6 | Confusing workflow | Partially working | Pages were named after internal steps (Analyze, Single report, Validate, Methods). Project actions were hidden in a header. | Organised as Projects, Import & Process, Explore Cohort, Research & Validation, Export & Reports, plus "Test a profile". | `test_gui_is_organised_around_the_workflow` |
| 7 | Confusing terminology | Partially working | The κ tile was labelled "Cohen's κ" next to an inter-rater κ with a different value. | Relabelled "κ, Accio vs reference". | — (label) |
| 8 | Misleading message | Partially working | A disk failure was answered with "run the analysis again, check the duplicate policy". | The advice now matches the cause. | e2e "export interrupted" |
| 9 | Broken GUI | Broken | Icons failed ("image doesn't exist") when a second window was created in the same process. | Icon cache reset per window. | `test_project_save_reopen_keeps_run_details` (second window) |
| 10 | Broken GUI | Partially working | On pages without header buttons, the title was pushed down by an empty frame. | Empty header area collapsed. | e2e screenshots |

## Behaviour checked and left unchanged (methodology)
- **"No new aneurysm" reads as Possible.** "No new" is deliberately a pseudo-negation: in follow-up reports it means a known lesion persists. A report with only "No new aneurysm" therefore scores as a historical mention.
  - In the demo, treated aneurysms in the history are expected as Likely or Possible.
  - Changing this rule would be a methodology change and needs your approval.
- **Identical normal templates are flagged.** Identical normal-report templates in different patients are flagged "possible duplicate (template?)" and are not removed. On templated data such as the demo this gives many flags (117 of 301). The summary says that templates are the usual cause.

## Known limitations
- **Windows not verified.** The Windows executable, the installer and the frozen self-test (which now includes the demo end to end) are configured in CI but have **not run**. The branch has not been pushed. Clean-machine installation also has not been done.
- **Synthetic data is too easy.** The demo is template-based, so 100% agreement on it says nothing about accuracy on real reports.
- **Timelines only in Excel.** Patient timelines and size follow-up are in the Excel results, not shown in the window.
- **One input per run.** A study kept in several files must be combined first, or run separately.
- **Partial redaction.** Rule-based redaction misses unlabelled names and places. Accio does not de-identify data and makes no HIPAA claim.
- **No OCR.** Scanned PDFs are listed as not analysed.
- **Unsigned installer.**

## Remaining defects, prioritised
1. **D1: No manual correction of findings in the window.** A user cannot override a wrong classification or measurement, or record why. This needs a design decision: how corrections enter the research analyses and how they are recorded and shown in exports. That decision is yours before it is built.
2. **D2: Timelines are not visible in the window.** Patients, Follow-up and Timeline exist only in Excel. A read-only patient view in Explore Cohort would close the gap; it is a new view.
3. **D3: One input per run.** Several files of one study cannot be combined into one cohort in the window.
4. **D4: Noisy template flags.** Template duplicates flood the "Duplicate check" column (see above). A clearer split of "template" from "possible duplicate" would help.
5. **D5: Windows unverified.** Clean-machine installation and the CI run are pending a push.
