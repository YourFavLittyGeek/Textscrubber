# Accio 1.8.8 — Research Integrity Corrective Release

Baseline: 1.8.7, commit `94aa707` (branch `claude/accio-audit-rebuild`, preserved unchanged).
Work branch: `claude/accio-1.8.8-research-integrity`. All evidence uses synthetic data only.

This release fixes findings F1–F14 from the independent forensic audit of 1.8.7. It makes no change to the
1.8.3 weighting methodology, adds no statistical estimator, does not change the scientific definition of the
reference standard, never adjudicates clinical disagreements automatically, and adds no cloud or network processing.

Each `docs/audit/evidence_1.8.8/fN_*.py` script runs unchanged against either tree
(`python fN_repro.py <tree>`). Outputs for both versions are stored beside the scripts.

## Findings, fixes and evidence

| # | 1.8.7 failure (reproduced) | 1.8.8 fix | Evidence | Tests |
|---|---|---|---|---|
| F1 | If only the Review ID column was sorted (or two IDs were swapped), labels moved to the wrong patients without any warning (4 of 5 patients mislabelled). | Every reviewer copy carries a per-row check code bound to its Review ID and copy. Rows that do not match are refused. 1.8.6/1.8.7 coded workbooks without row codes are refused (re-export required; no fallback). | `f1_repro_output_*` | `test_row_integrity_188` |
| F5 | A failed export left a `.accio-export` folder, with the MRN key, beside the shareable files. | Transactional export: a journal, `.part` files and an atomic replace. Previous files are moved to the protected app area. Interrupted exports are offered for recovery at start-up. | `f5_*` | `test_crash_recovery_188`, `test_transactional_187` |
| F2 | The same file could be loaded as both reviewers, giving perfect kappa (1, 1, 1). | One workbook per named reviewer, each with a unique copy ID and its own codes. A copy, or byte-identical content, submitted twice is refused. | `f2_*` | `test_reviewer_copies_188` |
| F3 | Reviewer 1's labels were used silently as the reference standard, and could be saved without a choice. | The reference standard must be chosen explicitly (single reviewer / reviewer 1 / reviewer 2 / adjudicated). It is disclosed in every report. Adjudication import verifies its manifest and is all-or-nothing. Agreed labels are kept; disagreements or missing labels stay unresolved until adjudicated. | `f3_*` | `test_reference_188` |
| F6 | "none", "-", "control" were read as Negative and "likely" as Positive. | Coded workbooks accept only 1, 0 or I. Legacy words need explicit confirmation of the vocabulary; anything else is reported, not guessed. | `f6_*` | `test_strict_labels_188` |
| F7 | A reviewer sample could be exported without any privacy review, with identifiers leaked. | Redaction is on by default. A passage-level privacy review is mandatory before export. Keeping a flagged passage requires a reason. Decisions are recorded in the key. | `f7_*` | `test_privacy_review_187/188` |
| F8 | Rule detection on the synthetic battery was 80%, with 10 identifiers missed and 2 clinical sentences altered. | Identifier rules fixed (labelled IDs, accession formats, phones, PO boxes, dotted IDs). Detection is now 90%, with 5 missed and 0 clinical sentences altered. Ruleset `1.8.8-1`. | `f8_privacy_battery_output_*` | `test_deid_188` |
| F10 | Export ran with no record of what was redacted or kept. | Privacy decision sheet in the key and flags in the adjudication manifest. | `f7_*` | `test_privacy_review_188` |
| F4 | Degenerate samples showed zero-width confidence intervals as if they were precise. | Intervals that are degenerate or uninformative are shown as "Not estimable", with the reason. The estimators are unchanged. | `f4_*` | `test_intervals_188` |
| F9 | A learned profile could be validated on its own training patients. | Profiles record provenance (salted patient hashes, label source, design). Validating on any training patients is refused. | `f9_*` | `test_profile_provenance_188` |
| F11 | A workbook left open in Excel gave a generic error. | Clear locked-file message; nothing is partly written. | — | `test_misc_188` |
| F12 | The frozen program and the installer were never exercised in CI. | `Accio.exe --self-test` runs 5 checks (imports, profiles, classification, redaction, transactional export). Windows CI runs it frozen, then installs silently, runs it from the installed copy, and uninstalls. PyInstaller is pinned to 6.22.3. | — | `test_selftest_188` |
| F13 | Keys sat next to the shared files. | Keys are kept in `Documents/Accio/keys` (configurable), with warnings for cloud or shared folders. | — | `test_crash_recovery_188`, `test_misc_188` |
| F14 | A fixed sampling seed was used. | A random seed is generated and recorded per sample. | — | `test_misc_188` |

## Backward compatibility

- Coded reviewer workbooks from 1.8.6 and 1.8.7 have no row codes and are refused, with a message to re-export (approved Q1).
- Reports from earlier versions remain readable. Profiles learned before 1.8.8 have no provenance and are marked as such. For those profiles, overlap with validation patients cannot be checked, and the report says so.

## Known limitations

- Rule-based redaction misses unlabelled names and places (5 of 50 identifiers on the synthetic battery). Accio does **not** de-identify data and does **not** claim HIPAA compliance. The manual review is the safeguard.
- Row check codes detect sorting and swapping. They are not cryptographic, and they do not detect a reviewer who copies label values from one row to another.
- The mapping digest is unkeyed. It detects accidental mismatch, not deliberate forgery.
- Publishing the reviewer copies and the key is transactional per file, with verification and rollback. It is not atomic across files at the filesystem level.
- The installer is unsigned.
- The Windows CI steps (tests, frozen self-test, silent install) have not run yet, because the branch has not been pushed. PyInstaller 6.22.3 is unverified on CI until then.
- None of this is evidence of diagnostic performance or clinical validation.

## Clean-machine Windows verification (manual)

1. On a Windows 10/11 machine with no Python and no earlier Accio, download `Accio-Setup-1.8.8.exe` from the CI artifacts.
2. Install it as a normal user. Confirm the Start-menu entry, and that the program starts offline (network disabled).
3. Run `"%LOCALAPPDATA%\Programs\Accio\Accio.exe" --self-test` (or the installed path). All 5 checks should pass, and a JSON file is written.
4. Load the synthetic sample. Classify it, then export to Excel. Confirm the MRN appears in the main export.
5. Make a reviewer sample for two named reviewers:
   - the privacy review dialog appears;
   - keeping a passage without a reason is refused;
   - two workbooks are made, and the key is in `Documents\Accio\keys`;
   - no files are left over beside the workbooks.
6. Load one reviewer's workbook as both reviewers: this must be refused. Then sort only the Review ID column of a copy: it must be refused.
7. Try to save validation before choosing a reference: it must be refused.
8. End the program during an export (Task Manager), then restart. It should offer recovery.
9. Uninstall. Confirm that the program folder is removed and that `Documents\Accio` is kept.
