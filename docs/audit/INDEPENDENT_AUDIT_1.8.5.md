# Accio 1.8.5 — Independent Forensic Code Audit

This is an engineering audit only. It is not a clinical validation, a privacy certification or a regulatory assessment. Every fixture used is synthetic. No production code was changed during the audit.

## 0. Audit baseline

| Item | Value |
|---|---|
| Branch | `claude/accio-audit-rebuild` |
| HEAD | `836fa52af2208309af522cbcf676aa1a48787f1d`, the exact commit under audit (HEAD == 836fa52) |
| Working tree | clean at the start; only this report and `docs/audit/evidence_1.8.5/` were added |
| Version reported | `accio.__version__` = `1.8.5`; installer.iss, README and CHANGELOG agree (`test_versions_agree` passes) |
| Commits in scope | `ab658a7` (1.8.5 code), `836fa52` (1.8.5 docs); parent `3e098e7` (1.8.4) |

The reproduction scripts and their outputs are in `docs/audit/evidence_1.8.5/`:

| Script | Output | What it covers |
|---|---|---|
| `probe.py` | `probe_output.txt` | findings |
| `hand.py` | `hand_output.txt` | hand-calculated statistics |
| `gui_refuse.py` | — | GUI refusal path; run under Xvfb |

The scripts need the repository on `sys.path`.

**Auditor's note on independence.** This audit was carried out by the same assistant that wrote 1.8.5. Treat it as a structured self-audit with reproduced evidence, not as an independent third-party review. One claim in the 1.8.5 report turned out to be false (finding M1).

---

## A. Executive conclusion

**Verdict: PASS WITH CONDITIONS.** The code is not suitable for merging or for use by external reviewers until H1, M1 and M2 are fixed.

**Correct, and verified by reproduction:**
- the core statistics;
- patient-level sampling;
- duplicate and incomplete eligibility;
- hand-calculated weights and estimates;
- the indeterminate-label handling (never negative, weights withheld);
- the chronological endpoints;
- the fail-closed checks that exist;
- the absence of structured identifiers and predictions from the reviewer workbook.

**Real defects found:**
- **H1.** A wrong key file silently maps review codes to *other patients*. Unweighted metrics are then computed on the mis-assigned labels. A warning is shown, but the numbers are produced and can be saved.
- **M1.** The GUI does not catch `ReviewExportError`. The 1.8.5 report and CHANGELOG claim that it "explains refusals"; that claim is **false**.
- **M2.** `export_review` does not check that the sample it is given matches the design's sampled list, or that the sampled patients are unique.

There are also further moderate gaps in privacy, robustness and reporting (section C).

---

## B. Claim verification matrix

| 1.8.5 claim | Result | Evidence | Limitation |
|---|---|---|---|
| Protocol sheet in the reviewer workbook | **Verified** | `export.py:535-574`, sheet written at `:697-702`; probe G | The rules are generic, and several terms are undefined (section E). |
| One patient-level label per patient; all eligible reports shown, in chronological order | **Verified** | `export.py:621-664`; `hand.py` shows 2/1/1/1/1 reports, with the confirmed duplicate and the incomplete report excluded | Holds only when the sample has one report per patient. Not enforced (M2). |
| Annotations are never used as labels | **Verified** | `research.py:208-215`; `gui.py:1005-1009`; GUI smoke test from 1.8.5 | — |
| Indeterminate is never negative; weights withheld | **Verified** | `research.py:218-243`, `:567-572`; `hand.py` "with I" | Indeterminate is reported as "no label" downstream (M3). |
| Reviewer workbook has no MRN, accession, file name, class or score | **Verified** for structured fields | probe F: all XML parts scanned, no hidden sheets, defined names, comments or hyperlinks | Free text still holds identifiers (M5). |
| Crosswalk kept separately; labels returned match exactly | **Partially verified** | Normal round-trip correct (`hand.py`). Unknown codes stay unmatched. | The key's Design ID is not checked before translation (H1). A mix of codes and MRNs is resolved silently (M4). |
| "De-identification not guaranteed" | **Verified** (statement accurate) | probe deid | It misses more than the docs imply (M5). |
| Chronological first/last dates from date_key; ambiguous, invalid and missing excluded and counted | **Verified** | `export.py:620-623, 650-656`; probe G (8 formats in one patient) | L2 |
| Report order agrees with the endpoints | **Verified** | the same `date_key` is used for both the sort and the endpoints (`export.py:620-623`, `:650`) | — |
| Patient export refuses: no design, no results, no or invalid policy, policy mismatch, fingerprint mismatch, stray report | **Verified** (each condition) | `export.py:594-617`; `test_reference_protocol_185.py`; no file is written on refusal (checked) | The sample is not checked against the design (M2). |
| "GUI … explains refusals" | **Failed** | `gui.py:1802-1806` catches only `PermissionError`; `gui_refuse.py` shows `UNCAUGHT ReviewExportError` with no message box | M1 |
| Report-level export unchanged | **Verified** | `export.py:597-599, 676-689` | It has no cohort checks at all. That is unchanged from 1.8.4, but it should be documented as weaker. |
| 217 passed, 1 xfailed; pyflakes clean; CI green | **Verified** | sections H and 12 | CI does not test the installer on a clean Windows machine. |

---

## C. Findings

### Critical
None found.

### High

**H1 — Wrong key file maps review codes to other patients.**

*Location:* `research.py:323-331` (`translate_labels`), `gui.py:1839-1843`.

*Reproduction:* `probe.py` section F-A.
1. Export workbook A, where RV-0001 = MRN111 and RV-0002 = MRN222.
2. Export workbook B from the same cohort, where RV-0001 = MRN444 and RV-0002 = MRN333.
3. Load the labels from A with B's key.

*Actual:*
- The labels become `{'MRN444': True, 'MRN333': False}`.
- Verification fails (the Design ID differs), but `validate()` still matches 2 labels and computes strict TP=1 and TN=1 **for the wrong patients**.
- The GUI shows a warning and then displays these unweighted figures. They can be saved.

*Expected:* When the key's Design ID differs from the workbook's Design ID, translation must not happen, and the labels must be reported as unmatched.

*Consequence:* Labels are attributed to the wrong patient, and the sensitivity and specificity describe a fabricated pairing. In 1.8.4 the IDs were MRNs, so a wrong key could not re-assign labels. **This is a 1.8.5 regression.** Codes are sequential and identical across designs, which makes it likely.

*Fix (smallest safe change):*
- `translate_labels(labels, design, labels_design_id)` returns `{}` plus a reason when the IDs differ.
- The GUI does not call `validate` with untranslated or mis-translated codes.
- Optionally, add a design-specific prefix to codes (e.g. `RV-<4 chars of Design ID>-0001`).

*Tests:* wrong key → 0 matched; missing key → 0 matched; right key → exact match.

### Moderate

**M1 — GUI does not handle `ReviewExportError`, and the documentation claims it does.**

*Location:* `gui.py:1802-1806`.

*Reproduction:* `gui_refuse.py`. It patches `export_review` to raise, then calls `make_review_sample`.

*Actual:* The exception propagates. In the packaged app, Tk logs it to `accio.log`, and the user sees nothing.

*Expected:* A message box with the refusal reason.

*Consequence:*
- The user gets no feedback.
- The CHANGELOG (1.8.5 "GUI … explains refusals") and the 1.8.5 report contain an untrue statement.
- In the normal GUI flow the refusal should not trigger, because the sample and the design come from the same results. So the practical impact is low, but the documentation inaccuracy is a research-integrity issue.

*Fix:* Add `except ReviewExportError as e: messagebox.showerror(...)`, and correct the CHANGELOG and report.

*Test:* a GUI test with `export_review` patched to raise.

**M2 — `export_review` does not check the sample against the design.**

*Location:* `export.py:600-617`.

*Reproduction:* `probe.py` section F-B.
- A design drawn for [MRN111, MRN222] exports a workbook for [MRN333, MRN444] under the same Design ID.
- A sample with two reports of the same patient exports two codes for one patient: crosswalk `{'RV-0001': 'MRN111', 'RV-0002': 'MRN111'}`.

*Expected:* Raise an error if `[review_id(r) for r in sample]` ≠ `design["sampled"]`, or if patient keys repeat.

*Consequence:*
- The Design ID mislabels the workbook.
- A patient can get two independent labels that translation then merges silently (last one wins), with no conflict detected.
- Only API callers are affected; the GUI builds a consistent sample.

*Tests:* other-sample → refuse; duplicate patient → refuse.

**M3 — Indeterminate is not distinguished from missing after label loading.**

*Location:*
- `collect_labels` reports the count (`research.py:243`), but `LabelsDialog._ok` does not pass it on (`gui.py:1031-1039`);
- `verify_design` and `validate` see only "Sampled cases without a label" (`research.py:370-372`, `:439-441`);
- `sampling_weighted` reports "N … have no label" (`research.py:567-572`);
- with `NONRESPONSE_ADJUSTED`, indeterminate cases are treated as ignorable nonresponse and appear in the "missing" bounds.

*Reproduction:* `probe.py` section F-E and `hand.py`. The warning reads "1 sampled cases have no label", and no output contains "indeterminate".

*Expected:* Separate counts for indeterminate, missing, conflicting and unrecognised labels in the validation results, the GUI and the validation workbook.

*Consequence:* A reader cannot tell "the reviewer could not decide" from "the reviewer did not answer". Indeterminacy may be informative, so missing-at-random is doubtful.

*Fix:* Carry the `collect_labels` info through to `validate()` and `export_validation`.

*Test:* an output containing an indeterminate count separate from the missing count.

**M4 — Codes and MRN labels for the same patient are resolved silently.**

*Location:* `research.py:329-331`.

*Reproduction:* `probe.py` section F-C. `{'RV-0001': True, 'MRN111': False}` becomes `{'MRN111': False}`.

*Expected:* When translation makes two labels collide, treat it as a conflict, drop the label and count it.

*Consequence:* A mixed or edited workbook can silently flip a label. The outcome depends on dictionary order.

*Fix:* Detect collisions in `translate_labels`.

*Test:* collision → conflict.

**M5 — Free-text privacy: de-identification is weak and inconsistent.**

*Location:* `deid.py`, used at `export.py:626-629`. The GUI turns it on only through the run option, which is off by default.

*Reproduction:* `probe.py` section F-F, plus a direct `deidentify` check.
- **Missed:** bare names ("John Smith"), a short MRN after the word "MRN" ("MRN 98765"), and street addresses ("12 Oak Street").
- **Removed:** dates inside the text ("measured 2024-03-01" → "[DATE]"). Those dates are clinically needed for longitudinal measurement review, while the structured "Report date" column stays visible.
- The Exam column is never de-identified.

*Consequence:* The reviewer workbook is pseudonymised, not anonymised. With de-identification off (the default), all free-text identifiers reach the reviewer.

*Fix:* Document this prominently in the About and Protocol sheets. Make the de-identification choice explicit at export time. Do not redact dates inside the text in review exports, or make that a separate option.

**M6 — Two-file write is not atomic; the key file is overwritten silently.**

*Location:* `export.py:710` (workbook saved first) and `:744` (key saved second).

*Reproduction:* `probe.py` section F-D.
- With the key path blocked, the export fails with `IsADirectoryError`, and the reviewer workbook is **left behind with no key**.
- A re-export to the same name silently replaces the old key file.

*Expected:* Write both files to temporary names, then rename them. Warn before overwriting an existing key.

*Consequence:*
- An orphaned reviewer workbook cannot be matched back.
- An overwritten key destroys the crosswalk for labels already sent out. This is unrecoverable, unless a reviewer returns labels from the old workbook, in which case H1 applies.

### Low

**L1 — Sequential codes with no check digit.** A transcription error such as RV-0012 → RV-0021 maps a label to another valid sampled patient. If both patients are labelled, it shows up as a repeat or conflict; otherwise it does not. *Fix:* add a check character.

**L2 — Date handling at export.**
- `date_key` re-parses each value with AUTO, so "15/03/2025" and "03/15/2025" in the same patient are both read (probe G). The normal pipeline flags such columns as "ok, but … mixes" (`dates.py:118-119`), but the reviewer workbook does not show that flag.
- When `Date status` is absent (API callers), the "Date problem" column is blank for undated reports.
- Time zones are validated but not converted, which is documented (`dates.py:29-31`).

*Fix:* surface the column-level "mixes" status in the Date problem column.

**L3 — Key-file handling.**
- The key file is saved unencrypted next to the reviewer workbook.
- Its name contains "(do not share)", and the GUI shows a warning.
- File permissions are not restricted.

This is acceptable for internal use only. Before external reviewer use, document that the key must be stored apart from the workbook.

**L4 — Protocol target condition (not verified).** The GUI takes the target condition from the currently selected profile (`gui.py:1804`), which might differ from the profile used for the analysis if the user switches profiles. This was not reproduced.

**L5 — Caller's design is mutated.** `export_review` adds keys to the caller's `design` dict (`export.py:692-696`). This is harmless today but surprising.

### Informational

- **Workbook metadata.** The workbook metadata (docProps) contains only creator "openpyxl" and timestamps. There are no hidden sheets, defined names, comments, hyperlinks or embedded objects. The file name is "Accio review sample YYYY-MM-DD.xlsx".
- **Formula injection.** Cells starting with "=" are stored as text (`export.py:51-59`); verified, data_type `s`. Cells starting with "+", "-" or "@" are written as strings by openpyxl and are not evaluated as formulas.
- **Design ID.** The Design ID is a random UUID fragment, not derived from identifiers.
- **Error messages.** Error messages contain no identifiers. The log receives tracebacks, which may include file paths.
- **Report-level samples.** Report-level samples get no fingerprint or eligibility checks at export (unchanged since 1.8.4). Verification happens later, in `verify_design`.

---

## D. Privacy inventory

Default GUI export (pseudonymous, de-identification off).

| Field | Reviewer workbook | Key file | Main analysis export |
|---|---|---|---|
| Review ID | RV-0001 / RV-0001-02 code | code + internal ID (MRN or "(no MRN) source") | — |
| MRN | not present (structured); **may appear in report text** | yes | yes (kept by user decision) |
| Accession number | not present (structured); may appear in text | yes | yes |
| Filename / source | not present | yes ("R:source") | yes |
| Report text | **full text** (de-identification optional and incomplete) | no | yes |
| Report date | valid ISO date per report; first/last per patient | no | yes |
| Exam | yes (not de-identified) | no | yes |
| Accio prediction | no | yes | yes |
| Accio score | no | yes | yes |
| Crosswalk | no | yes (Crosswalk sheet) | no |
| Design ID | yes (About) | yes | — |

**Pseudonymisation is not anonymisation.**
- The reviewer workbook replaces structured identifiers with codes, but it keeps quasi-identifiers (dates, exam, free text), and anyone holding the key can re-identify.
- This is neither anonymisation nor HIPAA Safe Harbor or Expert Determination de-identification. No such claim is made or supported.

## E. Reference-standard assessment

**What the protocol states.**
- The label is a patient-level conclusion drawn from the reports shown, not an independent diagnosis.
- Documented counts; confirmation is not required.
- Resolved counts as positive; "it was never there" counts as negative.
- Indeterminate is a separate answer.

**Ambiguities that let two qualified reviewers disagree:**
1. Positive includes "probable or consistent with", while Indeterminate cites "possible" and "cannot exclude". The terms "suspected", "suggestive of", "compatible with", "likely" and "cannot be excluded" are not assigned.
2. For conflicting reports the rule is "most specific and most recent". It does not say which wins when an earlier specific report conflicts with a later vague one.
3. Historical mentions ("history of …", "known …" without current imaging evidence) are not addressed.
4. "Resolved = positive" fits "ever had the condition" but not point-prevalence or status at a given time. The time window of the label is not stated beyond the data period.
5. There is no instruction for reports that mention the finding only in the clinical indication or request.

**Distinctions the protocol makes and does not make:**

| Distinction | Status |
|---|---|
| Documented vs confirmed | made |
| Resolved | made (counts as positive) |
| Incorrectly reported | made (counts as negative) |
| Indeterminate | made |
| Suspected | **not** made |
| Historical | **not** made |
| Status at time of interest vs ever | **not** made |

**Condition-specific needs.** For cSS, CAA-related inflammation, aneurysm growth and other longitudinal outcomes, the generic protocol is **not sufficient**. Studies need:
- condition-specific positive criteria (e.g. imaging criteria, a measurement threshold and modality comparability for growth);
- the index date and outcome window;
- handling of measurement-level disagreement;
- second-reader or consensus rules.

**Reproducibility.** The protocol is reproducible at the software level (the same text every time). Clinical reproducibility between reviewers has **not** been assessed; there are no inter-rater data.

## F. Statistical integrity assessment

**Hand-calculated synthetic cohort** (`hand.py`). The cohort contains:
- multiple reports per patient;
- three no-MRN reports;
- a confirmed duplicate;
- a suspected duplicate;
- an incomplete extraction;
- singletons.

**Expected eligible patient units**, worked out by hand:

| Policy | Likely | Possible | Unlikely |
|---|---|---|---|
| exclude_confirmed | 3 | 2 | 4 |
| exclude_confirmed_and_suspected | 3 | 1 | 5 |
| include_all | 4 | 1 | 4 |

The program output matches all three policies.

**Sample** (2 / 1 / 2 patients):
- Expected weights 1.5 / 2 / 2 match.
- Expected strict estimates: sensitivity 1.5/3.5 = 0.4286, specificity 4/5.5 = 0.7273, PPV 0.5. **Match.**
- Expected lenient estimates: sensitivity 1.0, specificity 0.7273, PPV 3.5/5 = 0.7. **Match.**

**Indeterminate and missing labels.** With one indeterminate label, weights are withheld (correct). The reason given is "have no label" (M3).

**Other checks:**
- No-MRN reports remain separate units (`patient_key`).
- One patient is counted once (`cohort_counts`).
- Nonresponse adjustment happens only when explicitly requested (`method`).
- Design and fingerprint verification works. Labels from another design are not verified and are not weighted. **However**, with codes they can still be mis-assigned in the unweighted output (H1).

## G. Regression assessment (1.8.4 → 1.8.5)

| Behaviour | 1.8.4 | 1.8.5 |
|---|---|---|
| Labels loaded with the wrong key file | MRN IDs; labels stay on the correct patients (unverified, unweighted) | **Codes re-assigned to other patients (H1). Regression.** |
| Patient-level `export_review` without results or policy | allowed | refused (intended) |
| Label "indeterminate", "unknown", "?", "uncertain" | counted as unrecognised | counted as indeterminate; the label set is identical (none were labels before) |
| Old MRN-based workbook plus old key | worked | still works: no crosswalk, so IDs pass through; header detection `startswith("patient-level reference label")` matches the old header |
| New workbook plus old key, or no key | — | codes remain unmatched (safe) |
| Classification, scoring, thresholds, rules, duplicates, 1.8.3 weights, 1.8.4 grouping | — | unchanged (diff of `ab658a7` touches only export, research labels and crosswalk, gui and tests) |

**Migration.** No data are rewritten. Old files are read as before.

## H. Test and CI evidence

**Local results:**

| Command | Result |
|---|---|
| `python3 -m pytest -q tests -rxs` | **217 passed, 1 xfailed** |
| `pytest --collect-only` | 218 collected |
| `python3 -m pyflakes accio` | clean |

- The xfail is `test_measurement_reference.py::test_reference_case[Bilateral MCA …]` ("sides given after the values are not split"). It predates 1.8.5.
- No tests are skipped.
- Lint covers `accio/` only. The test files have 2 pre-existing pyflakes warnings (unused imports in `test_regressions_v14.py`).

**CI** (run, job steps and artifacts checked via the GitHub API):
- **50112816795**: head `ab658a726f34…`, branch `claude/accio-audit-rebuild`, push, success. Every step succeeded: lint, tests, version consistency, building the exe, building the installer, and the uploads. Artifacts: `Accio-Windows` (12,863,644 B) and `test-results`.
- **50113298407**: head `836fa52af220…`, success, same steps. Artifacts: `Accio-Windows` (12,862,317 B) and `test-results`. The downloaded JUnit XML shows `tests=218 failures=0 errors=0 skipped=1`.

**Weaknesses in the 1.8.5 tests:**
- No test for a wrong key file (H1), the GUI refusal (M1), sample ≠ design or duplicate patients (M2), indeterminate propagation into the validation output (M3), translation collisions (M4), or a partial write (M6).
- `test_missing_design_results_or_policy_refused` checks the error type, but checks the message for only one case.

**Limitations:**
- The Windows installer was **not** installed or run on a clean Windows machine. A successful build does not show that the app works there.
- The GUI was exercised under Linux/Xvfb with message boxes stubbed.

## I. Required corrections

**Must fix before merging:**
1. H1: refuse translation when the Design IDs differ, and give no metrics on mis-translated labels.
2. M1: catch `ReviewExportError` in the GUI, and correct the CHANGELOG and the 1.8.5 report.
3. M2: check the sample against `design["sampled"]` and require unique patients.
4. Add the regression tests listed under each finding.

**Must fix before external reviewer use:**
1. M4: treat translation collisions as conflicts.
2. M6: atomic two-file write, and confirmation before overwriting a key.
3. M5: an explicit de-identification choice at export, a stated free-text risk in the workbook, and in-text dates preserved.
4. L1: check characters in codes.
5. L3: guidance on storing the key separately.

**Must fix before any clinical research claims:**
1. M3: report indeterminate separately from missing.
2. Condition-specific protocol criteria (section E).
3. An inter-rater or consensus process.
4. A pre-registered analysis of indeterminate and missing labels.
5. A clinical validation study. None of the current work establishes accuracy.

**Future improvements:**
- L2: surface the "mixes" date status.
- L4: tie the protocol to the run's profile.
- L5: do not mutate the caller's design.
- Optional encryption of the key file.

## J. Final recommendation

| Stage | Ready? |
|---|---|
| Continued internal development | **Yes** |
| Synthetic-data testing | **Yes** |
| Internal retrospective research | **Not yet.** Fix H1, M1 and M2 first, then this is acceptable with an IRB-approved, condition-specific protocol and the key file stored separately. |
| External expert review (workbooks leaving the team) | **No.** Fix the "before external reviewer use" items first. |
| Clinical deployment | **No.** Not designed, validated or assessed for clinical use. |

**Recommended next step before the aneurysm growth work:**
1. Authorize the H1, M1 and M2 fixes with their tests; these are small and local (`research.translate_labels`, `gui.make_review_sample`, `gui._labels_loaded`, the head of `export.export_review`).
2. Re-run this audit's probes.

No corrections were applied in this audit.
