# Accio 1.8.7: research integrity and reviewer workflow

**Status:** release candidate on branch `claude/accio-audit-rebuild`. Not merged, tagged or released.

**Starting commit:** `cb22b8f` (1.8.6 corrective audit).

**Commits**

| Commit | Change |
|---|---|
| `dee06c2` | M6: checked, rolled-back pair export |
| `4a6a32c` | Second reviewer: verified mapping, agreement, adjudication |
| `b391dde` | M3: five label states |
| `3c0d6be` | M5: redaction and privacy review |
| `cbefa42` | Single label pathway (`translate_labels` deprecated) |
| `0d43c04` | Test fix: tkinter-free check |
| the commit adding this file | Version 1.8.7 and docs. Its SHA is reported in the hand-over message and by CI, because a file cannot contain its own commit SHA. |

All tests use synthetic data only. Passing them is **not** clinical validation of any profile.

## 1. Defects reproduced

`evidence_1.8.7/repro.py` runs unchanged against both versions: `python repro.py REPO`.

**On 1.8.6** (`repro_output_1.8.6_baseline.txt`):

- **M6.** If the key file failed to write, the reviewer workbook was left behind with no key. A re-export silently overwrote the existing key, which orphaned workbooks already handed out.
- **Second reviewer.** A coded workbook was compared untranslated: `n = 0`, kappa NaN.
- **M3.** Indeterminate answers were reported only as "no label". The counts did not separate indeterminate, missing and invalid.
- **M5.** Labelled short IDs ("MRN: 4521"), accession numbers, street addresses, ZIP codes and DOB were not removed. Nothing flagged what remained.
- **Legacy path.** `translate_labels` with the wrong key re-assigned labels to the wrong patients without an error.

**On 1.8.7** (`repro_output_1.8.7.txt`) every one of these is corrected or refused. Names written without a title or label ("John Smith was seen.") are still **not** removed by the rules. They are flagged by the privacy scan, or removed when they match the record's own name field (section 5).

## 2. Code changes

### M6: `export.py`

- `export_review` writes both files into a temporary folder in the destination's folder.
- It re-reads them and checks them as a pair: Design ID, cohort fingerprint, stored and recomputed mapping digest, and unit count.
- It then publishes with `os.replace`, one file after the other.
- Existing files are replaced only with `overwrite=True`; the GUI asks "Replace BOTH?". Old files are moved aside and restored if publishing fails.
- If even the restore fails, `ReviewExportIncomplete` names a recovery folder and says not to use either file.
- Temporary files are removed in every other case.
- **Limit:** publishing two files is not atomic. A crash of the whole machine between the two renames can still leave one new file beside one old file. The pair check at label-load time (Design ID and digest) then refuses that mixed pair.

### Second reviewer: `research.py`, `export.py`, `gui.py`

**Verification.** `collect_label_states` and `translate_states` check reviewer 2 through the same `translate_verified` as reviewer 1. Reviewer 2 is refused if any of these holds:

- the key differs;
- the design ID differs;
- an ID is duplicated, unknown or missing;
- coded and MRN-based workbooks are mixed.

Matching is by ID only, never by row, order or filename.

**`rater_agreement` output:**

- the full 5×5 table;
- PP, NN, PN, NP, P-I, N-I and missing counts;
- 3-category agreement (Wilson CI) and kappa (bootstrap CI: 1000 resamples, seed 2026, reported as undefined if more than 10 % of resamples are undefined);
- binary agreement and kappa, with the denominator and the number excluded for I/missing/invalid;
- positive agreement 2a/(2a+b+c) and negative agreement 2d/(2d+b+c);
- prevalence and bias indices;
- notes: "kappa paradox" when PI > 0.5, bias when BI > 0.2, small n when n < 30, and undefined values with the reason.

**Adjudication.** `export_adjudication` writes:

- review codes only (refused if any unit lacks a code);
- both labels and both reviewers' notes;
- status "pending" and an empty final label.

It never resolves anything and never overwrites a file.

### M3: label states

- Positive, Negative, Indeterminate, Missing and Invalid are counted separately in:
  - `provenance`/`verify_design` info;
  - `validate` ("label counts" and warnings);
  - the weighting notes, per stratum;
  - the validation workbook (Reference labels block, stratum columns);
  - the GUI summary.
- Without a design, Missing is shown as "not known (no design)" rather than guessed.
- The 1.8.3 weighting rule is unchanged: weights are withheld unless every sampled unit has a 1/0 label. Only the explanation is now itemised.

### M5: `deid.py`, `export.py`, `gui.py`

**New rules:**

- labelled IDs of any length containing a digit;
- DOB;
- US street addresses;
- ZIP codes;
- the report's own MRN, accession, digit-bearing file stem, and name-like and ID-like metadata wherever they appear (`deidentify_for_review`, which keeps dates).

**`privacy_scan` flags:**

- possible names;
- numbers of 5 or more digits;
- dates;
- age 90 or over;
- e-mail and web addresses;
- street-like addresses.

**Where it shows up:**

- The GUI shows a privacy review (counts, redaction on/off, "dates shown", "not certified") before writing anything.
- Every flag is listed in the key file's "Privacy review" sheet.
- The reviewer workbook's About sheet states "pseudonymised, NOT certified de-identified" and that dates are shown.

### Single label pathway

- Review codes are translated only by `translate_verified` (or `translate_states`) with the workbook's provenance.
- `translate_labels` is kept for compatibility but deprecated. It refuses coded keys without provenance and passes MRN-based legacy labels through unchanged.
- The GUI never calls it.

## 3. Regression tests

| File | Tests | Covers |
|---|---|---|
| `test_transactional_187.py` | 22 | Workbook and key write failures (permission, disk full); validation failure of each file; unwritable folder; destination exists (each file, both); authorised overwrite; failure publishing the first or second file, with and without existing files (restored byte-identical); interrupt; unrecoverable rollback; GUI messages |
| `test_agreement_187.py` | 16 | Hand-calculated agreement; duplicates; wrong design; edited IDs; coded/legacy mix; reordered rows; adjudication codes-only and no-overwrite |
| `test_indeterminate_187.py` | 8 | Five states through import, validation, weighting notes and exports |
| `test_privacy_review_187.py` | 24 | Full, first and embedded names; short and long MRN; accession; DOB; phone; e-mail; address; ZIP; dates kept vs removed; multiple report dates; measurements and anatomy preserved; scan flags; About and Privacy review sheets; GUI cancel |
| `test_single_label_path_187.py` | 6 | Every public import path; no unverified translation in the GUI |

**Local runs on the final tree:**

- Python 3.13 (no tkinter): 310 passed, 20 skipped (GUI tests), 1 xfailed.
- Python 3.12 with tkinter: 330 passed, 1 xfailed.
- pyflakes is clean.
- The xfail is the known, documented 1.8.6 item, unchanged.

A real-window GUI smoke run is in `evidence_1.8.7/gui_smoke_187_output.txt`.

## 4. Hand-calculated agreement examples (all asserted in tests)

| Case | Table | Expected |
|---|---|---|
| Perfect agreement | PP 10, NN 10 | Agreement 1, kappa 1 |
| Complete disagreement | PN 10, NP 10 | Agreement 0, kappa −1 |
| Textbook 2×2 | a 20, b 5, c 10, d 15 (n 50) | p_o 0.70, p_e 0.50, **kappa 0.40**; PA 40/55 = 0.727; NA 30/45 = 0.667; Wilson 95 % CI for 0.70: 0.5625–0.8090 |
| 3-category | Includes I/I and I/P cells | 3-category kappa 0.36 vs binary kappa 0.66 over the P/N-only subset; the excluded count is reported |
| Imbalanced | a 1, b 2, c 2, d 45 (n 50) | p_o 0.92, p_e 0.8872, **kappa 0.0328/0.1128 = 0.291**; PI 0.88; PA 1/3; NA 90/94; "kappa paradox" note |
| All positive or all negative | 5 units, same category | Agreement 1, p_e = 1, so kappa is **undefined** (shown "—"), not 1; the other category's specific agreement is undefined |
| Zero denominator | No unit answered by both | n 0; every statistic undefined, with the reason |
| Missing | Reviewer 2 left 1 unit empty | Counted as Missing, excluded from both kappas, listed for adjudication |

The exact asserted values are in `tests/test_agreement_187.py`.

## 5. Privacy limitations (no guarantee is made)

- Accio does **not** de-identify. Reviewer workbooks are pseudonymised, with optional rule-based redaction. No HIPAA Safe Harbor, Expert Determination or other compliance is claimed.
- Dates are kept and **not shifted**, because the review needs the chronology. Every reviewer workbook says so.
- The rules miss:
  - bare names not in the record's fields (these are flagged as "possible name", but the flag list can miss them too);
  - city and place names;
  - unlabelled unusual ID formats;
  - relatives' names;
  - identifiers split across lines;
  - rare identifying facts.
- The privacy scan is a list for a person to check, not a verdict. "Nothing flagged" does not mean nothing is there.
- The key file is plain, unencrypted Excel.

## 6. Compatibility

- MRN-based 1.8.4 workbook/key pairs still load (no translation needed).
- 1.8.6 pairs load.
- 1.8.5-RC coded workbooks without a mapping digest are refused; re-export them. This was already true in 1.8.6.
- `inter_rater` (old API) is kept, and its value is shown in the GUI next to the new statistics.
- `collect_labels` and `translate_labels` are kept. `translate_labels` raises a DeprecationWarning and refuses coded keys without provenance.
- The GUI now always asks for privacy confirmation before a review export, and asks before replacing existing files.
- The classifier, profiles, thresholds and the 1.8.3 statistical method are unchanged.

## 7. CI

The Windows workflow (lint, pytest, version check, exe and installer build) runs on the push of the final commit. The result is reported in the hand-over message.

- Intermediate commits were tested locally only.
- **First CI run (`e4c740e`, run 50147704082): failed on Windows.**
  - Cause: `read_design` opened the key file with openpyxl in read-only mode and never closed it. On Windows the open handle blocked the `os.replace` publish (WinError 32). Linux does not lock open files, so local runs passed.
  - The atomic export turned this into a clean refusal ("nothing was changed"), but no export could succeed on Windows.
  - Fix: `read_design`, the export pair check and the GUI's label-workbook reader now close their workbooks in `finally`. The GUI reader would also have held the reviewer's workbook open.
- The installer has not been tested on a clean Windows machine.

## 8. Remaining risks

- The publish of two files is not atomic across a power loss (see M6).
- Redaction is incomplete (see section 5).
- The digest detects accidents, not deliberate tampering.
- The bootstrap CIs for kappa are approximate for small n.
- Agreement statistics depend on prevalence (notes are shown).
- The profiles themselves have not been validated against expert labels.

## 9. Readiness gates

| Use | Status |
|---|---|
| Continued development | **Ready** |
| Synthetic testing | **Ready** |
| Internal retrospective research | **Conditional.** Requires IRB/ethics approval, local privacy-office review of reviewer workbooks (dates and residual identifiers), key-file storage controls, and a site validation of the profile with two independent reviewers and adjudication. |
| Internal expert review | **Conditional.** Workflow is ready; the privacy review must be read for each export. |
| External expert review | **Not ready.** Needs data-sharing agreements, and a formal de-identification determination or a date-shifting method. |
| Clinical deployment | **Not ready.** No clinical validation, and the app is not a medical device. |

## 10. Principle applied

If an identity mapping, privacy status or statistical denominator cannot be established, Accio refuses the operation or shows the value as undefined, with the reason. It does not guess.
