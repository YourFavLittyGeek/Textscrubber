# Accio architecture: shared service layer (1.10, Phase 1)

Status: **Phase 1 only.** This page describes what exists in the code today. There is no web
application, no HTTP server, no browser interface and no new dependency. Later phases are plans,
not features, and are listed at the end only so the boundary is clear.

## What Phase 1 changed

The desktop window (`accio/gui.py`) used to contain the order of operations for the research
workflow: run the analysis, draw the review sample, load reviewer labels, compare a second
reviewer, choose the reference standard, adjudicate, learn a profile, save the validation report.
That orchestration now lives in `accio/services.py`, a module of plain functions:

* no GUI toolkit is imported (a test starts a fresh interpreter, imports `accio.services`, and
  checks that `tkinter`, `customtkinter` and `accio.gui` are not loaded);
* no rule is implemented there: every classification, sampling, weighting, label, reference,
  adjudication, learning and export rule is still in its original module (`engine`, `ingest`,
  `dates`, `deid`, `followup`, `eligibility`, `research`, `reference`, `export`, `transact`,
  `pipeline`, `project`, `suggest`, `selftest`); the service functions call them in the same order
  the window did;
* the window keeps its own state (`val`, `rater1`, `rater2_states`, `adjudication`,
  `reference_choice`, `ref_labels`, `labels1`); services take that state as arguments and return
  new values, so a refused call cannot leave half-changed state behind;
* failures are typed exceptions, all subclasses of `services.ServiceError`:

| Error | Meaning |
|---|---|
| `InputError` | the request cannot be carried out with this input (nothing to analyse, missing key file, too few labels) |
| `IntegrityError` | a provenance or identity check failed (wrong key, same file twice, changed adjudication workbook) |
| `RefusedError` | a research guard deliberately refused (training patients, no reference standard chosen, overwrite not allowed) |
| `FileLockedError` | the output file is open in another program |
| `OperationFailedError` | the operation failed (disk, memory) |
| `IncompleteError` | a transactional export could not be completed or cleaned up; recovery is needed |

The window catches these and shows the same messages as before (same prefixes such as
"The labels were NOT loaded; nothing was changed.").

## Service functions

| Function | Calls | Guards kept |
|---|---|---|
| `run_analysis` | `pipeline.prepare_reports`, `engine.analyze_many`/`analyze`, `pipeline.guard_incomplete`, `export.export` | partially extracted documents never counted as negative; input SHA-256 and settings recorded |
| `plan_review_sample` | `research.review_sample`, `sampling_design`, privacy preview/items | random seed recorded in the design; unit is patient when MRNs exist |
| `review_sample_files`, `create_review_sample` | `export.reviewer_names`, `reviewer_paths`, `key_path_for`, `export_review` | one workbook per reviewer, key kept apart, privacy decision required, no silent overwrite, transactional all-or-nothing |
| `load_reviewer_labels` | `research.read_design`, `translate_verified`, `provenance`, `validate` | coded workbook needs its own key; mismatched key refused; Missing/Indeterminate never become Negative |
| `load_second_reviewer` | `research.duplicate_submission`, `translate_states`, `rater_agreement`, `inter_rater` | same file or same copy is not two reviewers; same design and key required |
| `apply_reference` | `reference.reference_states`, `reference_table`, `research.validate` | no silent default to reviewer 1; adjudicated reference only with an imported adjudication |
| `export_adjudication_workbook`, `import_adjudication` | `export.export_adjudication`, `reference.import_adjudication` | only review codes written; import verified and all-or-nothing |
| `profile_guard` | `research.profile_provenance_status`, `training_overlap` | a learned profile is never validated on its training patients |
| `learn_profile` | `research.learn_weights`, `Profile.save` | reference must be chosen with two reviewers; original profile unchanged |
| `save_validation_report` | `export.export_validation` | reference must be chosen with two reviewers |

Small helpers moved unchanged: `describe_filters`, `safe_filename`, `label_file_meta`,
`labels_workbook_info`, `needs_key_file`, `require_reference`, `adjudication_shown_ids`.

## Not changed

Project file format, Excel outputs, classification rules, sampling and weights, check codes,
reviewer provenance, reference-standard rules, adjudication rules, learning, transactional export,
self-test. Results are described as "Accio's original output" or "automated result"; nothing here
implies clinical validation.

## Not built (later phases, plans only)

A local web interface, an HTTP layer, a browser front end, a launcher, manual-correction overlays
and combining several inputs are **not** part of the code. Any of them would call the services
above rather than re-implement the rules.
