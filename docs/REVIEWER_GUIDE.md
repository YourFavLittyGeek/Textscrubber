# Accio expert review: reviewer, second-reviewer and privacy guide (v1.8.8)

This guide covers how to create a review sample, how reviewers label it, how to compare two reviewers, how to adjudicate, and what Accio does and does not do for privacy.

None of this is a clinical validation. Software tests show that the steps behave as described on synthetic data. They do not show that a profile is accurate.

## 1. Creating a review sample (study team)

1. Run the analysis (Import & Process), then open **Research & Validation** and press **Create review sample…**.
2. **Privacy summary.** Accio shows:
   - how many reports the reviewers will see;
   - whether rule-based redaction is on (on by default; Run options → "Redact report text in reviewer workbooks");
   - that report dates are shown;
   - how many possible identifiers its automated check still flags.
3. **Passage-level privacy review (mandatory).** Every passage that the automated check flags is listed, with the text around it. For each one, choose:
   - **Redact**: it is replaced by [REDACTED];
   - **Edit**: you type the replacement;
   - **Keep**: you must give the reason (for example, a date needed for the chronology).

   Enter who reviewed the passages. Nothing is written until every passage has a decision; Cancel writes nothing. Your decisions, your name, the redaction ruleset version and the counts are recorded in the key file's **Privacy review** sheet.
4. **Reviewers.** Enter the name or initials of each reviewer, separated by commas. Each reviewer gets their **own workbook** (`… - <name>.xlsx`), with its own copy ID and its own row check codes. Never give two reviewers the same file.
5. **Key file location.** The key file (`… - Accio key (do not share).xlsx`) goes to **Documents\Accio\keys** by default. To change this, use **Key files folder…**. Accio warns if the folder looks cloud-synchronised (OneDrive, Dropbox, Google Drive, iCloud, Box, SharePoint), is a network share, or is the same folder as the reviewer workbooks.
6. **How the files are written.**
   - All files are first written to a transaction folder in Accio's protected area (`%LOCALAPPDATA%\Accio\transactions`). That folder is never the destination folder.
   - The files are checked as a set, then each is put in place.
   - Files you agreed to replace are moved to `%LOCALAPPDATA%\Accio\previous exports`, never deleted.
   - If anything fails, everything is rolled back. If clean-up fails, Accio says so and names the folder; it may hold a copy of the key (MRNs).
   - **Crash or power cut.** The next time Accio starts, it lists the unfinished export and what is on disk. You choose: **restore the previous state**, **keep the new files** (only if they are all in place and check out as a set), or **decide later**. Nothing is deleted until you choose. A file that someone changed since the crash is never deleted.
   - Several files cannot be published in a single atomic step on an ordinary file system. Accio publishes them one after the other, and recovers as described above.
7. **Keep the key file apart** from the reviewer workbooks, in a folder or drive with restricted access.
   - It holds MRNs, accession numbers, Accio's answers, the code-to-patient crosswalk and every reviewer copy's row check codes.
   - It is not encrypted.
   - Without it, the reviewers' labels cannot be matched.

## 2. Labelling (each reviewer)

- Read the **Protocol** sheet first.
- On **Patient labels**, give one label per patient after reading all of that patient's reports on the **Reports** sheet. Use only:
  - **1** = positive;
  - **0** = negative;
  - **I** = indeterminate (the reports do not allow a decision).

  Words such as "none", "-", "yes" or "likely" are **not accepted**. They are counted as not recognised, never guessed.
- Leave a label empty only if you did not review that patient. Empty is counted as **missing**, which is not the same as indeterminate.
- Use **Reviewer notes** for reasons, especially for I.
- Do **not** change the **Review ID** or **Row check** columns. You may sort **whole rows**. If a single column is sorted or moved, the workbook is refused when labels are loaded, because the labels could then belong to other patients.
- Work **independently**, on your own named copy, without seeing the other reviewer's answers.

## 3. Loading labels and comparing two reviewers (study team)

1. Go to **Load labels…**, choose reviewer 1's workbook, then the **key file saved with it**.
   - Accio checks:
     - that the key belongs to the workbook (Design ID, mapping digest);
     - that the workbook is one of the reviewer copies recorded in the key, with its reviewer name unchanged;
     - that **every row** carries its own Review ID and row check code, each exactly once.

     Any mismatch refuses the import, and nothing is changed.
   - The digest and row checks catch accidental mix-ups and partial sorting. They do not protect against deliberate editing of both files.
   - With one reviewer, the report states "Reviewer 1 labels (single reviewer; no second review)".
2. The results show separate counts for positive, negative, indeterminate, missing and invalid answers. Indeterminate and missing are **never** counted as negative.
3. Go to **Load second reviewer…**, choose reviewer 2's workbook.
   - It is verified against the **same** key and design.
   - It is refused if it is the same file as reviewer 1's, the same reviewer copy (even re-saved), or the same named reviewer.
   - Identical answers from two different copies are accepted: that is real agreement.
4. Agreement is computed over the design's review units, matched by ID. The results include:
   - the full table (positive, negative, indeterminate, missing, invalid);
   - 3-category and binary agreement and kappa;
   - positive and negative agreement;
   - prevalence and bias indices;
   - Wilson CIs for proportions and bootstrap CIs for kappa.

   An interval that cannot describe the uncertainty is shown as **"not estimable"** with the reason. Reasons are:
   - too few units;
   - kappa undefined;
   - more than 10 % of resamples undefined;
   - every resample identical (zero width).

## 4. Reference standard and adjudication

The rules for each review unit (reviewer 1 × reviewer 2):

| Reviewer 1 | Reviewer 2 | Final label |
|---|---|---|
| 1 | 1 | 1 (agreed) |
| 0 | 0 | 0 (agreed) |
| I | I | I (agreed; stays indeterminate) |
| 1 | 0 | adjudication required |
| 1 | I | adjudication required |
| 0 | I | adjudication required |
| missing | any answer | adjudication, otherwise unresolved |
| invalid | any | repair or adjudicate |
| missing | missing | unresolved |

1. **Disagreements for adjudication…** writes a workbook of every unit that needs adjudication.
   - It uses review codes only and gives each row its own row check.
   - Reviewer notes are scanned for possible identifiers, and you are told the count.
   - What was sent is recorded in Accio's protected area.
2. The adjudicator re-reads each unit using the Protocol, and for every row either:
   - sets **adjudicated**, with a final label of 1, 0 or I and a **reason**; or
   - sets **not adjudicated**, so the unit stays unresolved.

   Do not edit the Review ID, row check or reviewer columns. Sorting whole rows is fine.
3. **Load adjudication…** imports it. The import is all-or-nothing. It is refused if any row is:
   - still pending;
   - adjudicated without a reason, or with a final label other than 1, 0 or I;
   - changed in its reviewer labels;
   - out of place (IDs moved), missing, duplicated or unknown;
   - from another design.
4. **Reference standard…**: with two reviewers you must choose the reference before the validation report can be saved (or a profile learned):
   - reviewer 1 labels;
   - reviewer 2 labels;
   - **agreed labels only**;
   - **adjudicated reference** (agreed labels plus adjudicated units).

   Unresolved units are left out, never counted as negative.
5. The validation report names the reference standard. Its **Reference standard** sheet gives each unit's reviewer labels, final label and source (agreed, adjudicated or unresolved), with the adjudication reason, date and adjudicator. Original reviewer labels are kept.

## 5. Learned profiles

**Learn weights → new profile** records, inside the new profile:
- the training cohort size;
- the training patients as salted hashes (the salt stays in Accio's protected area; no MRN is stored);
- the label source and reference standard, the design, the configuration and the versions.

Accio **refuses to validate a learned profile on any of its training patients**. A profile learned on another installation cannot be checked, and the report says so. Learned profiles made before 1.8.8 are reported as **unverified**.

## 6. What the privacy features are, and are not

| Term | Meaning | What Accio does |
|---|---|---|
| Pseudonymisation | Direct identifiers replaced by codes; a separate key can re-identify | Review codes in reviewer workbooks; the key is kept separately |
| Automated redaction | Patterns removed by rules | On by default for reviewer workbooks. It removes: record numbers after a label (MRN, M.R.N., hospital/NHS number, patient ID, accession, study ID), also short, dotted, hyphenated or spaced ones; names after titles or labels; the report's own recorded MRN, accession and name fields; phone numbers with a label or phone-like grouping; e-mail and web addresses; street addresses and PO boxes; UK postcodes and US ZIP codes; dates of birth. In the main analysis export, dates as well. |
| Passage-level review | A person decides on every flagged passage | Mandatory before each reviewer export; recorded in the key file |
| De-identification | Data no longer reasonably identifiable | **Not achieved or claimed.** Redaction is incomplete (below), and dates and free text remain. |
| HIPAA Safe Harbor | Removal of all 18 listed identifier types, plus no actual knowledge of re-identifiability | **Not met.** Dates more specific than the year are kept in reviewer workbooks, and free-text identifiers can remain. |
| HIPAA Expert Determination | A qualified expert certifies very small re-identification risk | Not performed. Needs your institution's privacy office. |

**What redaction cannot catch** (and the automated check may or may not flag):
- names without a title or label that are not in the record's name fields (e.g. "Bertha reports headache");
- city or place names;
- unusual ID formats without a label;
- identifiers split across lines;
- relatives' names;
- rare conditions or events that identify someone;
- anything inside images.

On the synthetic adversarial battery in `docs/audit/evidence_1.8.8`, 37 of 50 identifiers were redacted, 8 more were flagged for the passage review and 5 were missed entirely. No clinical sentence of the battery was altered.

**Dates.** Reviewer workbooks keep report dates and dates in the text, because a longitudinal review needs the chronology. Dates are **not shifted**.

**Never** share a reviewer workbook outside the approved team without your institution's privacy review.

## 7. Older files

- **1.8.4 MRN-based** workbook/key pairs still load. Their IDs are MRNs, and there is nothing to translate. Word labels need your confirmation of how each word is read.
- **1.8.5 release-candidate** workbooks (review codes without a mapping digest) are refused; draw and export a new sample.
- **1.8.6 and 1.8.7** coded workbooks are refused because they have no row checks: it cannot be proven that each label is still on its own patient's row. Export a new review package with 1.8.8 and have it reviewed again. There is no weaker fallback.
