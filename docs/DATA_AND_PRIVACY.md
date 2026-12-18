# Where Accio keeps data, and privacy

Accio works offline. It is rule-based, uses no cloud service or telemetry, and sends nothing over the internet. Reports are only read on this computer.

## Where files are

| What | Desktop (Accio) | Web (Accio Web) |
|---|---|---|
| Profiles, settings | `Documents\Accio` (`profiles\`, `settings.json`) | the same profiles folder; web settings in `%LOCALAPPDATA%\Accio\web\settings.json` |
| Projects (`.accio`) | where you save them | `%LOCALAPPDATA%\Accio\web\projects` |
| Results and other outputs | where you save them | `%LOCALAPPDATA%\Accio\web\outputs` (downloaded through the browser) |
| Uploaded inputs | — (read in place) | `%LOCALAPPDATA%\Accio\web\uploads`, deleted when Accio Web stops and at the next start |
| Project backups | `%LOCALAPPDATA%\Accio\backups` (last 5 per project) | the same |
| Key files (review samples) | `Documents\Accio\keys` by default, apart from the workbooks | the same |
| Export journals (recovery) | `%LOCALAPPDATA%\Accio` | the same |
| App state (recent projects, jobs) | — | `%LOCALAPPDATA%\Accio\web\state.sqlite` (names and times only; no report content) |
| Log | — | `%LOCALAPPDATA%\Accio\web\accio-web.log` (failures only: the error type and source line; no patient data) |

`%LOCALAPPDATA%` is not synchronised by OneDrive by default. The uninstallers never delete these folders. Delete
them yourself when a study's data must be removed. Backups and outputs contain patient data.

## What is in each file

* **Results workbook**: one row per report, with the MRN (kept on purpose, as the identifier for your study), the
  class, the evidence and the measurements. Report text is included only if you tick *Include report text*. Optional
  rule-based redaction replaces common identifier patterns.
* **Project file**: the results (including report text, needed to show evidence), run settings, sources (file
  names and SHA-256), corrections, audit trail and research state.
* **Reviewer workbooks**: review codes (RV-####) instead of MRNs. Report text is shown after the privacy review you
  completed, redacted where you chose.
* **Key file**: links review codes to patients. Keep it apart from the workbooks.

## Accio Web in the browser

* Patients are addressed in page addresses by a keyed hash, never by MRN.
* The page stores nothing in browser storage. The session is an HttpOnly cookie that ends when Accio Web stops.
* Error messages give the type of problem, never report text or file contents.
* See `WEB_SECURITY.md` for what is and is not protected.

## Limits

Rule-based redaction is not guaranteed de-identification. Accio makes no claim of HIPAA compliance or regulatory
certification. Results are automated output to support research review; they are not clinical diagnoses and have
not been clinically validated.
