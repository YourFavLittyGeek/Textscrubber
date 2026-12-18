# Accio Web — user guide

Accio Web shows Accio in your browser. Everything stays on this computer. The pages follow the study workflow in
the left menu. Results are Accio's automated output (rule-based), not a clinical diagnosis.

## 1. Projects
Create a project with a name, or open one from the list (most recent first). The list also shows projects you
imported. **Import a project file** copies a `.accio` file (from Accio 1.9 or 1.10, desktop or web) into Accio Web's
project folder. The original stays where it was.

With a project open you can **Rename**, **Save** (projects are also saved after each analysis and correction),
**Download project file**, **Close**, and restore an earlier version from **Backups** (made automatically before
every save; the last 5 are kept). Deleting a project moves its file to the backups folder.

## 2. Import & Process
1. **Add files** (Excel `.xlsx`/`.xlsm`, `.csv`, or report documents `.txt`, `.rtf`, `.docx`, `.pdf`) or **Add a
   folder**. You can add several inputs. Each keeps its name (editable) as its source.
2. For each spreadsheet, check the **column mapping**. MRN and Report text are required; Accession, Report date and
   Exam are optional. Accio guesses the columns and you can change them. Use **Preview first rows** to check.
3. For a folder whose subfolders are one per patient, keep **One subfolder per patient** ticked. The subfolder name
   is then the MRN. Files of an unsupported type (for example old `.doc`) are listed as "Unsupported" in the
   extraction report and are not read.
4. Choose the **profile** and options: duplicate handling (Mark / Remove / Keep), the duplicates policy for the
   research analyses, follow-up over time and its stable margin, and whether to include report text or redaction
   in the Excel file.
5. Click **Run analysis**. Progress is shown, and **Cancel** stops at the next safe point; nothing is written then.
   When it finishes you see what was read, what failed and why, the patients, and what needs checking.

With several inputs, the same report found in two inputs is marked as a duplicate (across sources). Each result
row says which input it came from (`Source input`).

## 3. Explore Cohort
The patient table shows one row per patient: class, reports, first–last date, measurements, duplicates, sources
and data warnings. Use search (MRN, source, warning), the class filter, *Only patients with data warnings*, sorting
and paging. Reports without an MRN are grouped as *No MRN (identity unresolved)*.

Click a patient to see:
* **Timeline**: measurements over time per lesion, with the existing labels Increased / Decreased / Stable /
  Fluctuating and the stable margin used. Each series says how it was matched: *confirmed by location*, *uncertain
  match* (flagged for checking), *not matched (no location given)*, or *single series*. These labels are Accio's
  arithmetic on reported numbers; they are not independently validated clinical growth criteria.
* **Reports** in date order, each with its class, score, duplicate or exclusion status and source. Click
  **Show evidence** to see the matched terms, their status (affirmed, negated, uncertain…), points, measurements
  with their sentence, and the report text with the matches highlighted.

## 4. Corrections
Under a report's evidence, **Correct a value…** records a manual correction of the classification, a measurement,
the report date or the MRN. Accio's original output is shown read-only next to it. Enter the corrected value,
your name or initials (required) and a reason. A correction never changes the original result. It is a separate,
attributed record. You can withdraw a correction; the withdrawal is recorded too, and the history is kept.

The **Corrections** page lists corrected reports, with the original beside the corrected value, and the full
correction log. **Export corrected results** writes a separate workbook (corrected results, correction log, about).
Corrections are not used for learning, validation, the review sample or the reference standard. See
`CORRECTIONS_AND_PROVENANCE.md`.

## 5. Research & Validation
The same workflow as the desktop app (see `RESEARCH_WORKFLOW.md`):
1. **Review sample**: Accio proposes a stratified, blinded sample. Check the privacy items (redact, edit or keep
   each flagged passage), enter your name, name the reviewers, and create the package. You get one workbook per
   reviewer and a key file (keep it apart from the workbooks).
2. **Load reviewer labels**: upload a completed workbook, check the columns and how words are read, and give the
   key file. Load reviewer 1, then optionally reviewer 2 (agreement and κ are shown).
3. With two reviewers, **choose the reference standard**. To adjudicate, download the adjudication workbook, complete
   it, and upload it.
4. **Metrics** (sensitivity, specificity and more, with intervals and design weights where they apply),
   **Learn a profile** (refused if it would be validated on its own training patients), and **Save the validation
   report**.

## 6. Export & Reports
Every output of this session (results workbook, corrected results, reviewer workbooks, key file, adjudication
workbook, validation report, project file) can be downloaded here.

## 7. Test a Profile
Paste one report and see the class, score, evidence and measurements for the chosen profile. Nothing is saved.

## 8. Settings & Diagnostics
Defaults for new analyses, your reviewer name, and diagnostics: version, storage locations and sizes, and any
interrupted jobs or incomplete exports (with **Restore**). No patient data is shown here.
