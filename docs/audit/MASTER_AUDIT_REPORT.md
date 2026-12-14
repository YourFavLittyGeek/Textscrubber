# Accio — Master audit report (v1.3 → v1.4)

Branch `accio-v1.4-engineering`, based on `caeb777` (v1.3). Every file under `accio/`, `tests/`, the
profiles, batch files, installer and CI workflow was read. Each claim below links to a test or a
measurement in this folder.

## 1. What Accio really is
The repository is called *Textscrubber*, but **Accio is not a text cleaner and makes no text transformations.**
It is a **rule-based clinical-NLP screener**. It reads free-text reports (mainly radiology), finds the concepts
defined in a *search profile*, judges the context of each mention, scores the evidence and classifies each
report as **Likely / Possible / Unlikely** for one diagnosis. The first use case is inflammatory cerebral
amyloid angiopathy (CAA-ri) on brain MRI. The results go to Excel for research cohorts.

| Question | Answer (from the code) |
|---|---|
| Problem solved | Finding patients with a diagnosis among thousands of free-text reports without reading them all |
| Users | Clinician researchers (radiology/neurology), research coordinators; offline Windows 11 PCs |
| Input | Excel/CSV (one report per row, column mapping) or a folder of .txt/.rtf/.docx/.pdf |
| Preserved | The report text, character for character, plus MRN/accession/date (MRN is kept in all exports by user decision) |
| Modified | Nothing in the report. v1.4 adds a *matching view* (look-alike characters normalised, invisibles removed) used only for matching, with offsets mapped back |
| Different from a text tool | Context-aware matching (negation, hedging, history, family history, sections), weighted scoring, validation statistics, provenance |

## 2. Architecture map
```
             ┌──────────── gui.py (CustomTkinter, 4 pages) ─────────────┐   cli.py (headless)
input ─► ingest.py ─► engine.py ─────────────► export.py ─► .xlsx (Summary, Patients, Results, Evidence, Run info, Profile)
 xlsx/csv   decode,     matching view → sections → sentences →            research.py ─► validation .xlsx, review sample
 folders    RTF, DOCX,  concept regex → fuzzy → context (_context) →      (Wilson CI, κ, logistic weights, roll-up)
            PDF         score → classify                                  project.py ─► .accio (gzip JSON) autosave
                                                                          ai.py ─► Ollama on localhost only (optional)
```
* **Threading.** Analysis, export and the AI reader run in daemon threads. UI updates go through a queue polled every 80 ms (`_ui`/`_poll`).
* **State.** Settings in `Documents\Accio\settings.json`, profiles in `Documents\Accio\profiles`, autosave in `%LOCALAPPDATA%\Accio` (moved in v1.4).
* **No backend, no web front end.** A local desktop app is the right architecture for patient data: adding a server would create exposure without any benefit. The web-specific parts of the brief (browser compatibility, web workers, DOM rendering, localStorage) do not apply and were not invented.

## 3. Workflow traced
Pick profile → choose file → map columns (MRN and text required) → Run → `_worker`: `read_table`/`read_folder` →
`analyze_many` → `export` (+ `run_info` provenance) → `_done` fills the tree, autosaves → double-click opens
a highlighted report with evidence → optional AI reader → Validate page: review sample → expert labels →
`validate` → tiles + confusion matrix → second reviewer κ / learned weights → validation workbook.

## 4. Findings summary
26 defects were confirmed, reproduced and fixed, each with a regression test. See [BUG_REGISTER.md](BUG_REGISTER.md).

| Severity | Count | Examples |
|---|---|---|
| P0 | 4 | RTF reports came out empty; one control character crashed the whole export; the AI reader could send text through a system proxy; the autosave of patient text sat in a folder OneDrive may sync |
| P1 | 11 | Invisible characters and Unicode dashes caused missed findings; "?" in a URL counted as uncertainty; one patient label was applied to every report; UTF-16 files were read as garbage; quadratic export (13 s per 1,000 rows) |
| P2 | 9 | Quadratic de-duplication, text-date sorting, duplicate headers, conflicting labels, AI button stuck after an error |
| P3 | 2 | Sort did not toggle; the CLI wrote no provenance |

Performance: batch analysis **+33 %**, Excel export **19× faster**, worst-case single report **13× faster**.
See [PERFORMANCE_REPORT.md](PERFORMANCE_REPORT.md).
Tests: 23 → **55**, all passing on Linux with Python 3.12. See [TEST_REPORT.md](TEST_REPORT.md).

## 5. Architectural judgement
* The split engine / ingest / export / research / GUI is sound, and no rewrite is justified. `gui.py` (~1,750 lines) is the one module that should be split, into one file per page and dialog, before more features are added.
* Rule-based matching is the right core for a research instrument: it is transparent, deterministic, auditable and reproducible. The optional local LLM is correctly a *second reader*, never the classifier.
* The weak points are NLP limits that are inherent and disclosed: sentence splitting at abbreviations, negation scope, and list-style templates. See [TEXT_PROCESSING_AUDIT.md](TEXT_PROCESSING_AUDIT.md).

## 6. What was not done (honestly)
* No Windows run in this audit: the installer, shortcuts, `pythonw` and DPI behaviour need a manual check on Windows 11. The CI workflow will build on `windows-latest`.
* No wholesale visual redesign: you chose the Percival design system deliberately in v1.1. Usability fixes were made instead. See [UI_UX_AUDIT.md](UI_UX_AUDIT.md).
* Nothing was pushed or merged. See [FINAL_HANDOVER.md](FINAL_HANDOVER.md).
