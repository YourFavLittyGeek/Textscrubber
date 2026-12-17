# Accio 1.8.5 — Reference standard protocol, privacy and export safeguards

Branch `claude/accio-audit-rebuild`. Start: `3e098e7` (1.8.4 docs; 1.8.4 code `4067e7f`). Code commit: `ab658a7`.
Release candidate, **not released, not merged, not tagged**. All tests use synthetic data. They check how the software behaves; they say nothing about clinical validity.

## 1. Files changed
| File | Why |
|---|---|
| `accio/export.py` | Adds `review_protocol()` and the Protocol sheet. Adds the `ReviewExportError` fail-closed checks. Pseudonymous review codes, with a Crosswalk sheet in the key file. Chronological first/last valid dates. Label columns now accept 1 / 0 / I. |
| `accio/research.py` | Adds `INDETERMINATE_WORDS` and `is_indeterminate`. `collect_labels` now counts indeterminate labels. `read_design` reads the crosswalk. Adds `translate_labels`. |
| `accio/gui.py` | Passes the profile and the de-identification option. Translates codes when labels are loaded. Shows the indeterminate count. Shows the refusal reason when an export is refused. Mentions the Protocol sheet and the codes. |
| `tests/test_reference_protocol_185.py` | New: the 1.8.5 tests (section 6). |
| `tests/test_regressions_v14.py` (B26) | The test now passes a design, the results and the policy, because the old call is now refused by design. It expects the Protocol and About sheets. The class moved to column F of the key, after the new "Review ID shown" column. The blinding assertion is unchanged. |
| `tests/test_longitudinal_184.py`, `test_patch_182.py`, `test_weighting_183.py` | These pass `pseudonymous=False` so that the MRN-based assertions stay identical. The 1.8.3 weighting tests also pass the results and the policy, which are now required. Sheet list gains "Protocol". No assertion was loosened. |
| `tests/test_second_pass.py` | `"indeterminate"` is now counted as indeterminate, not unrecognised. The expected dict changed accordingly; the conflict and repeat counts are unchanged. |
| `accio/__init__.py`, `installer.iss`, `README.md`, `docs/audit/CHANGELOG.md` | Version 1.8.5 and release notes. |

Not changed: classification, scoring, thresholds, NLP rules, extraction, duplicate detection, the highest-class patient endpoint, the 1.8.3 weighting maths, and the 1.8.4 grouping (except the safeguards).

## 2. Reference-standard protocol
The protocol is in the reviewer workbook (**Protocol** sheet) and in this section. It distinguishes three things:
* **Report-level finding.** Does this one report document the condition? This is used in report-level samples and in the optional annotations.
* **Patient-level conclusion from the reports.** This is what the reviewer labels in patient-level samples. It is a judgement over *all eligible reports shown*, ordered by valid date.
* **Independent clinical diagnosis.** This is **not** produced by Accio's review. The protocol says so explicitly.

| Topic | Rule |
|---|---|
| Target condition | The profile name and description. |
| Positive (1) | At least one report documents the condition as present / probable / consistent with, and no later report states that it was wrong. |
| Negative (0) | The reports do not document the condition, or document it only as absent or excluded. |
| Indeterminate (I) | Insufficient or contradictory evidence. **Never treated as negative.** The unit has no usable label and design weights are withheld. |
| Earlier positive, later negative | Resolved, treated or no longer visible means still positive. Only "was not present" (misread, artefact, corrected) makes it negative. |
| Conflicting reports | Use the most specific and most recent statement; otherwise Indeterminate, with a note. |
| Documented vs confirmed | Documented is enough. Confirmation is not required and not checked. |
| Eligible period / duplicates | The protocol states the duplicate policy and its text. Reports from outside the data set or excluded as duplicates are not shown. |
| Annotations | Optional and never used as the label (enforced by `label_column_problem`). |

**Limitations**
* The label can be no better than what the reports say.
* "Documented" is not "confirmed".
* Reports outside the analysed data set are invisible to the reviewer.
* The protocol is generic. A study should add condition-specific criteria, which Accio does not enforce.
* There is no second-reader or consensus workflow for indeterminate cases.

## 3. Privacy assessment
| Field / sheet | Content | Status in 1.8.5 |
|---|---|---|
| Patient labels: Review ID | **RV-0001** code (default) | Pseudonymous. With `pseudonymous=False` it is the MRN, as in 1.8.4. |
| Patient labels: dates | First and last valid report date | Kept. Dates are quasi-identifiers. |
| Reports: Report ID | RV-0001-02 (default) | Pseudonymous. Without the codes it is `R:<file name>`; file names can identify. |
| Reports: Accession | Shown only when `pseudonymous=False` | Direct identifier; removed by default. |
| Reports: report text | Full text | Kept, because the reviewer needs it. It may contain names, dates and places. Optional rule-based de-identification (`deid`, the run option). **De-identification is not guaranteed.** |
| Reports: exam, date problem | Exam description; status of an invalid date | Kept. Low risk. |
| Protocol / About | Policy, period, design ID, instructions | No patient data. The design ID is a hash of the sample. |
| Accio key (separate file) | MRN, accession, class, score, stratum report | Identifiers plus predictions. **Do not share.** |
| Crosswalk (in key) | Code → internal ID → MRN → report → accession | Re-identification table; kept separately. |
| Sampling design (in key) | Strata counts and fingerprint | No direct identifiers. |

* No Accio class, score, prediction or crosswalk appears in the reviewer workbook (tested).
* Labels returned with codes are mapped back exactly through the crosswalk. An unknown code stays unmatched and is never guessed (tested).
* Main analysis exports keep the MRN, as the user asked; pseudonymisation of those exports remains opt-in.
* This is not a claim of HIPAA compliance or of de-identification.

## 4. Date fix
* First and last dates now come from the sorted `date_key` values (chronological), not from lexical min/max of the raw strings.
* Ambiguous dates (e.g. 03/04/2025 with automatic order), invalid dates (e.g. 2025-13-45, free text) and missing dates are not used as endpoints. They are counted in "Reports without a valid date". The Reports sheet shows a "Date problem" column for them.
* Reports are sorted by the same key, with undated reports last, so the report order and the endpoints always agree.
* Tests cover ISO, day-first, month-first, ambiguous, invalid, missing, and a DMY case where lexical order would be wrong.

## 5. Fail-closed export
For `unit == "patient"`, `export_review` raises `ReviewExportError` and writes no file when any of the following holds:
* there is no design, or the design's unit is unknown;
* `results` is missing;
* the policy is missing or invalid (it is not taken from the design);
* the policy differs from the design's policy;
* the cohort fingerprint differs from the results supplied;
* a sampled report is not an eligible report of that cohort.

Report-level export still works with only the design. The GUI shows the refusal message instead of crashing.

## 6. Tests
`tests/test_reference_protocol_185.py` (15 tests) covers:
* the protocol is present, with its key topics;
* indeterminate is not negative, a mixed indeterminate and positive label is a conflict, and weights are withheld;
* no predictions or identifiers leak into the reviewer workbook;
* codes are unique, translate back exactly, verify and give weighted estimates, and stray codes stay unmatched;
* six date cases, plus the DMY-versus-lexical case;
* missing design, results or policy, and a mismatched policy;
* a cohort mismatch and a stray sampled report;
* a valid patient export and a report-level export;
* the annotation guard.

The 1.8.3 and 1.8.4 tests still pass.

Local results, run on this commit:
* `python -m pytest -q tests`: **217 passed, 1 xfailed** (the xfail predates this round).
* `python -m pyflakes accio`: clean.
* `test_versions_agree`: passed.

GUI smoke test (Xvfb, python3.12; message boxes stubbed):
* The review sample was saved with the sheets Patient labels, Reports, Protocol and About.
* The IDs were RV-0001….
* The Load labels dialog read 19 labels (10 positive, 9 negative, 1 indeterminate) and verified the design.
* The design was matched (19 units). Weights were withheld because one sampled unit was indeterminate.
* The annotation column was refused.

## 7. CI
* Code commit `ab658a7`: GitHub Actions run **50112816795** — **success**. The run included lint, pytest, the version check, the exe build and the installer build. Artifacts: `Accio-Windows` (12.9 MB) and `test-results`.
* Docs commit: a separate run is triggered by this commit; its ID is given in the final hand-off message.

## 8. Remaining limitations
* Pseudonymous codes do not remove identifiers inside the report text. `deid` is rule-based, optional and imperfect.
* Dates stay visible.
* The key file and its crosswalk are only as safe as where the user stores them. Accio does not encrypt them.
* Labels returned for a review workbook whose key file is lost cannot be matched.
* A pre-1.8.5 (non-pseudonymous) workbook still matches on MRN.
* Indeterminate labels lead to withheld weights. A non-response or indeterminate sensitivity analysis is left to the analyst (the explicit `NONRESPONSE_ADJUSTED` method exists).
* The protocol is not condition-specific, and there is no adjudication of reviewer disagreement.
* None of this establishes clinical accuracy.

---

## Correction (2026-12-17, after the independent audit)
Two statements above were **incorrect** for 1.8.5:
* "Shows the refusal reason when an export is refused" (section 1);
* "The GUI shows the refusal message instead of crashing" (section 5).

In 1.8.5 the GUI caught only `PermissionError`. A `ReviewExportError` was not shown to the user; it was written to the log (finding M1 of INDEPENDENT_AUDIT_1.8.5.md). This is corrected in 1.8.6; see CORRECTIVE_AUDIT_1.8.6.md. The rest of this report is left as it was written.
