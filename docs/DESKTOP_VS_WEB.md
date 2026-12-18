# Desktop (Accio) and browser (Accio Web): what is the same and what differs

## The same

Both programs call the same Python services and engine (`accio/services.py` and the rule modules), so for the same
input, profile and options they give **identical** results. This is tested (`tests/test_web_research_equivalence_110.py`):
the desktop's own worker and the web API run on the same synthetic workbook, and the test checks:

* classification, score, MRN, report ID, measurements and duplicate status of every report;
* every sheet of the Excel results, cell for cell (only the run time and the input's folder differ);
* the review sample for the same seed (units and privacy items);
* reviewer 1 and 2 metrics (strict and lenient, design-weighted, κ, disagreements);
* adjudication ID and reference-standard labels;
* the learned profile's weights and cross-validation summary;
* that a manual correction changes no result and no metric.

The research guards are the same in both, because they live in the services: privacy decisions, one workbook per
reviewer, key-file checks, row check codes, no silent reference default, all-or-nothing adjudication import, and
the training-overlap guard.

Project files (`.accio`) work in both. A project made in one opens in the other.

## Differences

| | Accio (desktop) | Accio Web |
|---|---|---|
| How it runs | a window | a local server on 127.0.0.1 and your browser; a small status window |
| Where your files go | you choose the paths in save dialogs | uploads are copied to Accio's private folder (deleted when Accio Web stops); outputs are saved in `%LOCALAPPDATA%\Accio\web\outputs` and downloaded through the browser |
| Several inputs in one run | no (one file or folder per run) | yes, each with its source label; duplicates detected across inputs |
| Patient table and timeline view | patient list in Explore; timelines and size follow-up in the Excel file | patient table with search, filter and sort; per-patient timeline chart, match status and evidence on screen |
| Manual corrections | not shown and not editable. Corrections made in Accio Web are **kept** when the project is saved in the desktop app (unknown sections are preserved) | record, withdraw, review and export corrections |
| Project backups and restore | — | automatic backups before each save; restore from the Projects page |
| Profile editor, term suggestions | yes | no (create and edit profiles in the desktop app; Accio Web uses the same profiles folder) |
| Extra profiles in the same run ("also run") | yes | no |
| Test a profile | yes | yes |

The desktop app was not changed in behaviour in 1.10. It gained the audit fixes (stale adjudication ID cleared,
typed errors, state transitions moved into services), format-2 project support and preservation of the new
sections.
