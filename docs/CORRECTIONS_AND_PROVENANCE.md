# Manual corrections and provenance

## Corrections are an overlay

A manual correction is a separate record next to Accio's original output. It never replaces the original:

* the results in the project are unchanged (the test suite checks that a correction changes no result and no
  validation metric);
* every view shows the original beside the corrected value;
* the corrected view and the corrected export are separate from the main results workbook;
* corrections are **not** used for learning, validation, the review sample, reviewer comparison or the reference
  standard.

Fields that can be corrected: classification (Likely / Possible / Unlikely), a measurement value, the report date
and the MRN.

## What each correction records

| Field | Meaning |
|---|---|
| `id` | unique ID of the correction |
| `report_key`, `report_id` | which report (a stable key from its source and report ID, and the report ID shown) |
| `field`, `measurement` | what was corrected |
| `original` | Accio's original output for that field, copied at the time of the correction |
| `corrected` | the corrected value (must differ from the original) |
| `reviewer` | who made it (required) |
| `reason` | why (optional, recommended) |
| `time` | when (UTC, ISO 8601) |
| `project_id` | the project it belongs to |
| `profile`, `profile_digest` | the profile, and a digest of its exact content, that produced the original |
| `accio_version` | the version that recorded it |

A **withdrawal** is also a record, with who, when and why, and the ID it withdraws. Withdrawn corrections stay in
the log. The effective (in-force) value is the latest correction of that field that is not withdrawn.

If the analysis is run again, earlier corrections are kept as history. They apply only where the same report
(same source and report ID) is still present, and the audit trail notes the re-run.

## Where corrections are kept

In the project file, section `corrections` (format version 2). The audit trail (section `audit`) lists what was
done in the project: analyses, sources, corrections, review samples, reviewer labels, reference choice,
adjudication, learning. Each entry has a time and a short description. Accio 1.10 desktop keeps both sections when it
saves a project, although it does not show them.

## Provenance of results

* **Sources** (section `sources`): for each input, its label, file name, type, SHA-256, number of reports and
  unreadable files, and the column mapping.
* **Runs** (section `runs`): when each analysis ran, the number of reports, the profile, the inputs, the Accio
  version and the options used. (The profile's digest is recorded with each correction and in the results
  workbook's *Run info* sheet.)
* The results workbook's *Run info* sheet repeats the input, profile, settings and version.
* Each result row with several inputs has `Source input`. Duplicates across inputs name the report they duplicate.
