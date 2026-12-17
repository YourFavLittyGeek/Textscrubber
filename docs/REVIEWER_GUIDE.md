# Accio expert review: reviewer, second-reviewer and privacy guide (v1.8.7)

This guide covers how to create a review sample, how reviewers label it, how to compare two reviewers, and what Accio does and does not do for privacy.

None of this is a clinical validation. Software tests show that the steps behave as described on synthetic data. They do not show that a profile is accurate.

## 1. Creating a review sample (study team)

1. Run the analysis, then press **Review sample…**.
2. **Privacy review.** Before anything is written, Accio shows:
   - how many reports the reviewer will see;
   - whether rule-based redaction is on (Run options → de-identify);
   - that dates are shown;
   - how many possible identifiers its automated check still flags.

   Cancel if this is not acceptable.
3. Accio writes **two files together**:
   - the reviewer workbook (`… .xlsx`);
   - its key file (`… - Accio key (do not share).xlsx`).

   Both are written to a temporary folder, checked against each other, and only then put in place.
   - If anything fails, neither file is published, and any files they would have replaced are left as they were.
   - Existing files are never replaced unless you confirm.
   - If an error leaves files in an unsafe state, Accio says so and names the recovery folder. Do not use either file in that case; delete them and export again.
   - Two files cannot be swapped in as a single atomic step on an ordinary file system. Accio publishes them one after the other and rolls back if the second fails.
4. **Keep the key file apart** from the reviewer workbook (another folder or drive, with restricted access).
   - It holds MRNs, accession numbers, Accio's answers and the code-to-patient crosswalk.
   - It is not encrypted.
   - Without it, the reviewers' labels cannot be matched. Replacing it makes earlier workbooks unusable.
5. Before sharing the workbook, open the key file's **Privacy review** sheet. It lists every flagged passage by review code; read those passages in the workbook.

## 2. Labelling (each reviewer)

- Read the **Protocol** sheet first.
- On **Patient labels**, give one label per patient after reading all of that patient's reports on the **Reports** sheet:
  - **1** = positive;
  - **0** = negative;
  - **I** = indeterminate (the reports do not allow a decision).
- Leave a label empty only if you did not review that patient. Empty is counted as **missing**, which is not the same as indeterminate.
- Use **Reviewer notes** for reasons, especially for I.
- Do **not** change, copy, delete or reorder-and-edit **Review IDs** (RV-0001 …). A workbook with duplicate, unknown or missing review IDs is refused when labels are loaded. Sorting the rows is harmless, because matching is done by ID, never by row.
- Reviewers must work **independently**: each on their own copy of the same workbook, without seeing each other's answers.

## 3. Loading labels and comparing two reviewers (study team)

1. Go to **Load labels…**, choose reviewer 1's workbook, then the **key file saved with it**.
   - Accio checks that the key belongs to the workbook: Design ID, mapping digest, and every review ID. Any mismatch refuses the import, and nothing is changed.
   - The digest catches accidental mix-ups. It does not protect against deliberate editing of both files.
2. The results show separate counts for positive, negative, indeterminate, missing and invalid answers.
   - Indeterminate and missing are **never** counted as negative.
   - Cohort-weighted estimates are withheld when any sampled unit lacks a 1/0 label, and the note says why (for example, "1 indeterminate").
3. Go to **Load second reviewer…**, choose reviewer 2's copy.
   - It is verified against the **same** key and design.
   - Any of the following is refused: a workbook from another sample, edited IDs, or a mix of a coded and an MRN-based workbook.
4. Agreement is computed over the design's review units, matched by ID. The results include:
   - the full reviewer-1 × reviewer-2 table (positive, negative, indeterminate, missing, invalid);
   - 3-category agreement and kappa;
   - binary agreement and kappa over units both reviewers called 1 or 0, with the number excluded for indeterminate shown;
   - positive and negative agreement;
   - prevalence and bias indices, with a note when they make kappa hard to read;
   - Wilson CIs for proportions and bootstrap CIs for kappa.

   Undefined values show "—" with the reason.
5. Go to **Disagreements for adjudication…**. This writes a workbook with review codes only (no MRN, no crosswalk, no Accio result). It lists every unit where the answers differ or either is missing or invalid, with both labels and notes.
   - Status is "pending" and the final label is empty.
   - Accio never resolves disagreements: no majority vote, no "latest wins". Adjudication is a separate, explicit step by a named adjudicator using the Protocol.

## 4. What the privacy features are, and are not

| Term | Meaning | What Accio does |
|---|---|---|
| Pseudonymisation | Direct identifiers replaced by codes; a separate key can re-identify | Review codes in reviewer workbooks; the key is kept separately |
| Automated redaction | Patterns removed by rules | Labelled IDs of any length (MRN, hospital/NHS number, accession); names after titles or labels; the report's own recorded MRN, accession and name fields wherever they occur; phone numbers; e-mail and web addresses; street addresses; UK postcodes and US ZIP codes; dates of birth. In the main analysis export, dates as well. |
| De-identification | Data no longer reasonably identifiable | **Not achieved or claimed.** Redaction is incomplete (below), and dates and free text remain. |
| HIPAA Safe Harbor | Removal of all 18 listed identifier types, plus no actual knowledge of re-identifiability | **Not met.** Dates more specific than the year are kept in reviewer workbooks, and free-text identifiers can remain. |
| HIPAA Expert Determination | A qualified expert certifies very small re-identification risk | Not performed. Needs your institution's privacy office. |

**What redaction cannot catch** (and the automated check may or may not flag):
- names without a title or label that are not in the record's name fields (e.g. "John was seen");
- city or place names;
- unusual ID formats without a label;
- identifiers split across lines;
- relatives' names;
- rare conditions or events that identify someone;
- anything inside images.

**Dates.** Reviewer workbooks keep report dates and dates in the text, because a longitudinal review needs the chronology. Dates are **not shifted**. Consistent date-shifting is not implemented, because shifting free-text dates safely and consistently cannot be guaranteed with rules. Every reviewer workbook therefore says that it contains dates.

**Never** share a reviewer workbook outside the approved team without your institution's privacy review.

## 5. Older files

- **1.8.4 MRN-based** workbook/key pairs still load. Their IDs are MRNs, and there is nothing to translate.
- **1.8.5 release-candidate** workbooks (review codes without a mapping digest) are refused; draw and export a new sample.
- **1.8.6** workbooks load as before. Their key files lack the "Privacy review" sheet, which is not needed for loading.
