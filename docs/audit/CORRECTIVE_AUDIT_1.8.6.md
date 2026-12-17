# Accio 1.8.6 — Targeted integrity corrections (H1, M1, M2)

This is engineering verification on synthetic data only. **It is not clinical validation, a privacy certification or a regulatory assessment.** No real patient data were used at any step.

The original audit, `INDEPENDENT_AUDIT_1.8.5.md`, and its evidence (`evidence_1.8.5/`) are preserved unchanged. The false 1.8.5 claim about GUI refusals is corrected by dated notes in `CHANGELOG.md` and at the end of `REFERENCE_STANDARD_PRIVACY_1.8.5.md`.

## 1. Baseline and commits

| | |
|---|---|
| Start | `ceee948` (audit report). The tree was clean. Branch `claude/accio-audit-rebuild`, version 1.8.5. |
| H1 | `3cb3cae`: verify that the key belongs to the workbook before translating |
| M1 | `5410b3d`: GUI shows export refusals |
| M2 | `7ab9c79`: exact sample of an unchanged design |
| Version / docs | `adc3c03`: 1.8.6, CHANGELOG, README, installer, dated correction, post-fix evidence |
| This report | the commit that adds this file |

Each of the three fix commits passes the full suite on its own. This was checked before committing, under Python 3.13 (GUI tests skipped: no tkinter) and Python 3.12 (GUI tests run).

## 2. Files changed

| File | Change |
|---|---|
| `accio/research.py` | Adds `KeyMismatchError`, `MAPPING_DIGEST`/`DESIGN_DIGEST`, `mapping_digest`, `design_digest`, `review_codes` and `translate_verified`. `read_design` keeps the raw crosswalk rows. `sampling_design` stores the design digest. `translate_labels` is marked unverified and is no longer used by the GUI. |
| `accio/export.py` | Writes the mapping digest to the workbook's About sheet and to the key's Sampling design sheet. Adds the M2 checks (design digest, exact sample, unique units and reports). Works on a deep copy of the design. |
| `accio/gui.py` | `LabelsDialog` passes the workbook's Design ID, mapping digest and every ID in the ID column. `_labels_loaded` refuses coded workbooks without a matching key and changes nothing on refusal. `make_review_sample` catches `ReviewExportError`. |
| `tests/test_integrity_186.py` | 37 new tests. |
| `accio/__init__.py`, `installer.iss`, `README.md`, `docs/audit/CHANGELOG.md` | 1.8.6 |
| `docs/audit/REFERENCE_STANDARD_PRIVACY_1.8.5.md` | Dated correction appended; the original text is untouched. |
| `docs/audit/evidence_1.8.6/` | Post-fix probe, GUI smoke script and their outputs. |

No changes were made to classification, scoring, thresholds, NLP rules, extraction, duplicate detection, eligibility, the 1.8.3 weighting maths, indeterminate handling or the 1.8.4 grouping.

## 3. H1 — Wrong key file

**Before.** Reproduced by `evidence_1.8.5/probe.py`, section F-A. With another design's key, `{'RV-0001': True, 'RV-0002': False}` became `{'MRN444': True, 'MRN333': False}`. `validate()` then produced TP=1 and TN=1 for the wrong patients, and the GUI displayed and could save these figures after a warning.

**Mechanism.**
- `mapping_digest` is SHA-256 over:
  - the Design ID;
  - the cohort fingerprint;
  - the unit;
  - the sorted mapping rows (code shown, internal review ID, report code shown, report).
- The digest is stored in **both** the reviewer workbook (About sheet, "Mapping digest") and the key file.

On import, `translate_verified(labels, key_design, workbook)`:
1. recomputes the digest from the key's crosswalk and provenance, and refuses if the key's stored digest differs (key edited);
2. refuses if the workbook's Design ID differs from the key's, or if the two digests differ;
3. refuses if the workbook's ID column has duplicate, unknown or missing review IDs, or if any label is for a non-code ID;
4. refuses if either file lacks provenance;
5. only then translates.

There is no fallback to MRN or other identifiers. Legacy pairs where **neither** file has a digest **and** the key has no codes (1.8.4 MRN workbooks) pass through unchanged, because there is nothing to translate. A coded key with no digest (made by the 1.8.5 release candidate) is refused, and the user must re-export.

**GUI behaviour.**
- A workbook carrying a mapping digest needs its key file, whatever design is selected.
- No key, an unreadable key, or any `KeyMismatchError` leads to an error message: "The labels were NOT loaded; nothing was changed." followed by the reason.
- `validate` is not called. `self.val`, `self.labels1` and the autosave are untouched. Nothing can be saved from the invalid mapping.

**Threat model.** The digest is **unkeyed**. It reliably detects *accidental* mismatch:
- the key of another project, cohort or design;
- an edited, truncated or swapped crosswalk;
- edited provenance;
- copied, edited or deleted review IDs.

It does **not** authenticate the files against someone who deliberately edits both and recomputes the digest. Protection against malicious tampering would need a secret key (e.g. an HMAC with a key held outside both files) or a signature. No such claim is made.

**After.** The post-fix probe (`evidence_1.8.6/probe_186_output.txt`) refuses the wrong key with: "The reviewer workbook belongs to design … but the key file to design … Choose the key file that was saved with this workbook." The correct key gives `{'MRN111': True, 'MRN222': False}`.

The GUI smoke test (real Tk window under Xvfb, `gui_smoke_186_output.txt`) ran two cases:
- **Correct key:** 19 labels were loaded (10 positive, 9 negative, 1 indeterminate). The design was verified, with 19 units matched. Weights were withheld because of the indeterminate label, which is unchanged behaviour.
- **Wrong key** (a second sample from the same cohort): an error was shown, and `val` and `labels1` stayed the same objects.

**Tests (H1):**

| Case | Result |
|---|---|
| Correct pair; end to end through verification and weighting | translates exactly; verified and weighted |
| Wrong key from another design | refused |
| Wrong key from another cohort | refused |
| Swapped crosswalk mapping | refused |
| Edited Design ID, mapping digest or cohort fingerprint in the key | refused |
| Missing digest in the workbook, in the key, or in both with codes present | refused |
| Reordered crosswalk rows and workbook rows | still matches |
| Duplicate, unknown or missing review IDs, or a label for a non-code ID | refused |
| Legacy MRN pair | passes through unchanged |
| Report-level pair | translates |

GUI tests: wrong key, no key and edited key are each refused, with no change, no metrics and no save (`validate` is patched to fail the test if it is called). A correct pair loads and verifies.

## 4. M1 — GUI export refusal

**Before.** Reproduced by `evidence_1.8.5/gui_refuse.py`: `UNCAUGHT ReviewExportError`, with no message box.

**Fix.** `make_review_sample` now has `except ReviewExportError`. This is the only GUI call to `export_review`, confirmed by grep. The handler shows:
- "The review sample was NOT created (no file was written)";
- the reason;
- what to do: run the analysis again, check the duplicate policy in Run options, and press "Review sample…" again.

It returns before the success message and before `open_path`. The handler catches only that exception: `PermissionError` keeps its own message, and any other exception still propagates to the log handler. Refusal messages contain no report text; at most they give counts and a Design ID.

**Tests.** The real `export_review` is driven through the GUI handler with each failure injected:
- missing design;
- missing results;
- missing policy;
- mismatched policy;
- cohort mismatch;
- ineligible sampled report (a confirmed duplicate).

For each one:
- the only message is a `showerror` containing "NOT created" and "Reason:";
- no `showinfo` and no `open_path`;
- no workbook or key file exists afterwards;
- a following normal export succeeds, so the project is still usable.

## 5. M2 — Sample must be exactly the design

**Before.** Reproduced by `evidence_1.8.5/probe.py`, section F-B. Another sample exported under the design's ID. Two reports of one patient exported two codes for the same patient.

**Fix.**
- `sampling_design` stores a "Design digest": SHA-256 over the Design ID, unit, policy, fingerprint, strata counts and sampled list.
- `export_review` deep-copies the design, then refuses when any of these holds:
  - the Design ID is missing;
  - the digest differs, i.e. the design was changed after sampling: ID, unit, policy, strata or sampled list;
  - the same report object appears twice;
  - a unit (canonical internal review ID) appears twice;
  - the sample's units are not exactly the design's sampled units, ignoring order;
  - any of the existing 1.8.5 checks fails: policy, fingerprint, results present, eligibility.
- Nothing is silently de-duplicated or reordered, and the caller's design is no longer mutated.
- These checks apply to both units. Report-level samples drawn with `sampling_design` are unaffected.

**After.** The same probe now prints "refused: The sample does not match the design …: 2 sampled patient(s) missing, 2 not in the design…" and "refused: 1 patient(s) appear more than once…".

**Tests (M2):**

| Case | Result |
|---|---|
| Exact sample, in any order; three reports of one patient shown together; two no-MRN units stay distinct | exported |
| Caller's design | unchanged |
| Missing, extra or other sample | refused |
| Duplicate patient or duplicate report | refused |
| Design listing the same patient twice | refused |
| Design ID, unit, sampled list or strata edited after sampling | refused |
| Changed policy or wrong cohort | refused |

## 6. Do the tests catch the defects?

The new test file was run against the unfixed 1.8.5 production code (a detached worktree at `ceee948`, with shims for the new names): **29 failed and 8 passed.**
- The 29 failures are the H1, M1 and M2 defect tests.
- The 8 that pass check behaviour that must keep working: a correct pair, reordered rows, a legacy pair, a report-level pair, no-MRN units, wrong cohort and changed policy (already refused in 1.8.5), a policy edit (already refused) and the end-to-end check.

## 7. Results

| Check | Result |
|---|---|
| `python3 -m pytest -q tests` (3.13, no tkinter) | **244 passed, 10 skipped, 1 xfailed.** The 10 skips are the GUI tests (`importorskip("accio.gui")`, no tkinter). |
| Same suite in a Python 3.12 venv with tkinter and customtkinter | **254 passed, 1 xfailed, 0 skipped** |
| Collected | 255 |
| xfail | `test_measurement_reference.py::test_reference_case[Bilateral MCA …]` (pre-existing) |
| `python3 -m pyflakes accio` | clean |
| Version consistency (`test_versions_agree`) | passed. `__version__`, installer AppVersion, README header and installer name, and CHANGELOG all say 1.8.6. |
| GUI smoke (real window, Xvfb, python3.12) | passed (section 3) |
| 1.8.5 audit probes re-run | F-B is now refused, and H1 is refused through the verified path. F-A still shows that the *legacy* `translate_labels` maps blindly; it is no longer called by the application. F-D (M6) is unchanged. |

**CI.** Run **50122399671** on head `adc3c03b8702c7e9a6a8f3dfd3b6d2bbdef7841f`, branch `claude/accio-audit-rebuild`: **success**.
- Every step succeeded: lint, tests, version consistency, building the exe, building the installer, and the uploads.
- Artifacts: `Accio-Windows` (12,871,153 B) and `test-results`.
- The JUnit XML shows `tests=255 failures=0 errors=0 skipped=1`, the skip being the xfail. **All 37 `test_integrity_186` tests ran on Windows, including the GUI tests.**
- The intermediate commits `3cb3cae`, `5410b3d` and `7ab9c79` were pushed together with `adc3c03`, so CI ran on the head only. Each intermediate commit was tested locally (section 1).
- The run for this report's commit is listed in the hand-off message.

**The installer was built, not installed or run on a clean Windows machine.**

## 8. Remaining limitations (not in scope; unchanged)

- **Inter-rater path (newly observed, not fixed).** The second-rater labels from a coded workbook are not translated, so `inter_rater` matches nothing (reproduced: n = 0, all agreement statistics NaN). It never assigns labels to the wrong patient, but inter-rater agreement does not work with coded workbooks. This has been so since 1.8.5. Fix: pass the second workbook through `translate_verified` with the same key.
- **M3.** Indeterminate labels are still reported as "no label" after loading.
- **M4.** Mixing codes and MRNs is now refused on the verified path, because an MRN is not a review code. The legacy `translate_labels` still resolves collisions silently, but it is unused by the application.
- **M5.** Free-text de-identification is weak and optional.
- **M6.** The two-file write is not atomic, and an existing key can be overwritten silently.
- **L1–L5** as listed in the audit: no check digit, date-status surfacing, key storage, the protocol's profile, and design mutation (L5 is now fixed by the deep copy).
- **Malicious tampering:** not protected against (section 3).
- **Workbooks from the 1.8.5 release candidate** must be re-exported to be loaded.
- **Protocol:** the generic protocol is unchanged and not condition-specific.

## 9. Readiness

| Stage | Assessment |
|---|---|
| Continued development | **Ready.** |
| Synthetic-data testing | **Ready.** |
| Internal retrospective research | **Acceptable for controlled internal use** now that H1, M1 and M2 are fixed, with these conditions: an approved, condition-specific protocol; the key file stored apart from reviewer workbooks; no reliance on inter-rater statistics with coded workbooks; and M3 and M6 addressed before results are reported. |
| External expert review | **Not ready.** M5 (free-text identifiers), M6 (atomic write and overwrite protection), M3 and the inter-rater path must be fixed first. |
| Clinical deployment | **No.** |
