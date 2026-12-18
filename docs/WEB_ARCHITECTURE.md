# Accio 1.10 architecture: two interfaces, one set of rules

Accio 1.10 has two independent programs that use the same Python code for every rule:

* **Accio** (`Accio.exe`, `run_accio.py`, `accio/gui.py`): the Windows desktop window, as in 1.9.
* **Accio Web** (`Accio Web.exe`, `run_accio_web.py`, `accio/web/`): a local browser interface. A small
  server runs on this computer only (127.0.0.1) and the browser shows the pages.

Neither program needs the other. They are installed separately and each can be removed without touching the other.

```
 Browser (React + TypeScript, prebuilt; accio/web/static)        Desktop window (customtkinter; accio/gui.py)
          │  HTTP on 127.0.0.1 only, session cookie + CSRF                        │
 FastAPI / Pydantic (accio/web/app.py)                                           │
   security.py (Host/Origin/session/CSRF/limits) · uploads.py · jobs.py           │
   workspace.py (open project, artifacts) · storage.py (SQLite app state)         │
          └───────────────────────────┬──────────────────────────────────────────┘
                     accio/services.py  (orchestration, typed errors, research state transitions)
                     accio/cohort.py    (patient table, timelines: views over the results; no new rule)
                     accio/corrections.py (manual-correction overlay; never changes results)
                                      │
   engine · ingest · pipeline · dates · deid · followup · eligibility · research · reference ·
   export · transact · project · suggest   (all rules; unchanged methodology)
```

## Shared services (`accio/services.py`)

All orchestration that used to live in the window is in plain functions with no GUI toolkit (a test imports
`accio.services` in a fresh interpreter and checks `tkinter`, `customtkinter` and `accio.gui` are not loaded).
The desktop handlers and the web routes call the same functions:

| Step | Service function |
|---|---|
| Analysis of one input | `run_analysis` (cancellable at safe points) |
| Analysis of several inputs | `run_analysis_inputs` (each input keeps its label in the `Source input` column; duplicates are detected across inputs) |
| Review sample | `plan_review_sample`, `review_sample_files`, `create_review_sample` |
| Reviewer labels | `read_label_file`, `collect_labels`, `guess_label_columns`, `first_reviewer`, `second_reviewer` |
| Reference standard, adjudication | `choose_reference`, `export_adjudication_workbook`, `add_adjudication` |
| Learning, validation report | `learn_profile`, `save_validation_report` |

The research state is one immutable value, `ValidationState` (validation, reviewer 1, labels, reviewer 2,
adjudication, adjudication ID, chosen reference, reference labels). Each transition returns a new state with
everything that depended on earlier inputs cleared. Loading reviewer 1 clears reviewer 2, the adjudication **and its
ID**, the chosen reference and the reference labels (audit finding M1).

Failures are typed (`services.ServiceError` subclasses, each with a `code`): `InputError` (input),
`IntegrityError` (integrity), `RefusedError` (refused; may carry a `warning`), `FileLockedError` (locked),
`OperationFailedError` (failed), `IncompleteError` (incomplete; recovery needed), `CancelledError` (cancelled).
The desktop shows them as message boxes; the web API returns them as JSON `{code, message, warning}` with a
matching HTTP status (400, 409, 423, 500, 409, 499).

## Web server (`accio/web/`)

| Module | Role |
|---|---|
| `app.py` | Routes. Every route calls services or the workspace; no rule is implemented here. Serves the prebuilt frontend from `accio/web/static`, confined to that folder. |
| `security.py` | One-time launch token → session cookie; CSRF token; Host and Origin checks; body-size limits; security headers. See `WEB_SECURITY.md`. |
| `uploads.py` | Validated uploads (type whitelist, content checks, safe relative paths, size and count limits), grouped into inputs. |
| `jobs.py` | One background job at a time (analysis); progress and cancel; jobs interrupted by a shutdown are marked as such on the next start. |
| `workspace.py` | The open project: results, validation state, corrections, audit trail, artifacts (downloadable outputs). |
| `storage.py` | SQLite database for app state only (recent projects, jobs). Project content is never kept in SQLite. |
| `launcher.py` | `Accio Web.exe`: free port, health check bound to this instance, browser, status window, single instance, `--self-test`. |

## Frontend (`web/`)

React 18 + TypeScript + Vite. Built once into `accio/web/static` (committed), so users need no Node.js. The
page keeps the CSRF token in memory only and uses no `localStorage`, `sessionStorage` or third-party resource.
Pages: Projects, Import & Process, Explore Cohort (patient, timeline, evidence, corrections), Corrections,
Research & Validation, Export & Reports, Test a Profile, Settings & Diagnostics.

## Project file format (`accio/project.py`)

`.accio` files are JSON. Format version 2 adds the sections `sources`, `runs`, `corrections`, `audit` and a
`project_id`.

* Version 1 (1.9) files open in 1.10 and are migrated in memory; they are rewritten only when saved.
* A file written by a newer Accio (format version > 2) is refused with a message to open it in that version, and
  1.10 refuses to save over it.
* Unknown top-level sections are kept and written back unchanged.
* When a project holds 1.10-only data (corrections, audit trail, several sources), the results are stored under
  `results_v2` and `results` is left empty, so Accio 1.9 cannot open the file and then save over the new sections.
* Every save first copies the previous file to the backups folder (5 kept per project); writes are atomic.

## Methodology

1.10 adds no classification, sampling, weighting, labelling, reference-standard, adjudication or learning rule.
The equivalence test (`tests/test_web_research_equivalence_110.py`) runs the desktop worker and the web API on
the same input and checks identical results, Excel sheets, sample, reviewer metrics, reference and learned weights.
