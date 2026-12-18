# Accio 1.10.0 — implementation and verification report

**Branch:** `claude/accio-1.10-web` (local commits only; nothing pushed, merged, tagged or released).
**Starting point:** Phase 1 commit `3492a10`, on top of the 1.9 work at `2812484`.
**Data:** synthetic only (the demo project and generated cohorts). No data was sent to any external service.
**Environment:** Linux container: Python 3.12 (with tkinter under a virtual display) and Python 3.13 (without), Node 22,
Chromium. **No Windows machine was available.** Windows builds run only in GitHub Actions after a push, and the push is
not authorised yet.

## 1. What was built

| Area | Status | Evidence |
|---|---|---|
| Audit fixes M1 (stale adjudication ID), M2 (typed errors), M3 (state transitions in services), low findings | Done | `tests/test_services_110.py`, `test_services_gui_110.py`; M1 is also checked through the web API in the equivalence test |
| Shared services used by both interfaces | Done | desktop handlers and web routes call `accio/services.py`; equivalence test |
| A. Projects: create, open, save, rename, recent, import (1.9 files), export, delete (moves to backups), backups and restore; format 2 with sections, migration, unknown sections kept, newer format refused, 1.9 cannot overwrite 1.10 data | Done | `test_web_api_110.py`, `test_project_corrections_110.py`, browser e2e |
| B. Import: several files and folders, column mapping, extraction failures (unsupported, corrupt, scanned), provenance, cross-input duplicates, missing MRNs, progress, cancel | Done | web API tests (multi-input duplicate, cancel, interrupted job), browser e2e (workbook + folder, 391 reports, 131 patients) |
| C. Explore Cohort: patient table, search, filter, sort, paging, detail, evidence, measurements, duplicates, warnings | Done | web API tests, browser e2e |
| D. Timelines: existing matching, match status (uncertain flagged), existing trend labels with margin and disclaimer | Done | web API test, browser e2e (screenshot) |
| E. Corrections overlay (original kept; reviewer, time, reason, project, profile digest; withdrawals; corrected view and export; not used in learning or validation) | Done | `test_project_corrections_110.py`, web API test, equivalence test (correction changes no result or metric), browser e2e |
| F. Research workflow (sample, privacy review, two reviewers, reference, adjudication, metrics, learning, report), all via the API | Done | `test_web_research_equivalence_110.py` (learning ran: 96 units) |
| G. Exports (transactional; results written to a temporary file and renamed) | Done | web API tests, browser e2e download |
| H. Test a Profile | Done | API test, browser e2e, launcher self-test |
| I. Settings and Diagnostics (no patient data; incomplete exports with restore) | Done | API tests, browser e2e |
| Local-first security (see `docs/WEB_SECURITY.md`) | Done | security tests in `test_web_api_110.py` (session, one-time token, cookie flags, Host, Origin, CSRF, headers, size limits, traversal, fake content, error leaks, static containment); browser e2e checks no external requests, no browser storage, one-time link |
| `Accio Web.exe` launcher (free port, instance health check, single instance, status window, browser, clean stop, `--self-test`) | Done; Windows build not run | self-test passed from source and from a **Linux** PyInstaller build; status window checked under a virtual display |
| Installer `Accio-Web-Setup-1.10.0.exe` (`installer-web.iss`), CI steps | Written; **not run** | needs a push to run in Windows CI |
| Documentation | Done | `docs/INSTALL.md`, `WEB_USER_GUIDE.md`, `DESKTOP_VS_WEB.md`, `DATA_AND_PRIVACY.md`, `WEB_SECURITY.md`, `RESEARCH_WORKFLOW.md`, `CORRECTIONS_AND_PROVENANCE.md`, `KNOWN_LIMITATIONS.md`, `WEB_ARCHITECTURE.md`, `CHANGELOG.md`, README |

## 2a. Windows CI (GitHub Actions, windows-latest), run 50301861223, commit `27788b1`
All steps passed:
- frontend type check, component tests and build;
- lint, the full test suite and the desktop end-to-end test through the real window;
- the browser end-to-end test against the real Accio Web server;
- version consistency;
- builds of `Accio.exe`, `Accio Web.exe` and both installers;
- frozen self-tests of both programs;
- for each program: silent install, a self-test of the installed program, and silent uninstall.

The installers are in the *Accio-Windows* artifact.

The first run (`bee230e`) failed one test: on the slower Windows runner, the desktop and web runs straddled a minute,
so the workbook write times differed. The test now ignores write times. No product change was needed.

## 2. Tests run (final code)

| Suite | Result |
|---|---|
| Full pytest suite, Python 3.12 with tkinter and web dependencies | **611 passed, 1 xfailed** (the known xfail: "sides given after the values are not split") |
| Full pytest suite, Python 3.13 without tkinter or web dependencies | 504 passed, 73 skipped (GUI and web tests need those packages), 1 xfailed |
| pyflakes `accio/` | clean |
| Desktop end-to-end through the real window (`demo/e2e_workflow.py`) | **36 of 36 steps working** |
| Desktop e2e outputs compared with the pre-1.10 baseline | the three results workbooks are identical except the version string and run time. Review-sample, key, adjudication and validation files differ only through the new random sampling seed of each run (different units, codes and bootstrap intervals); κ point estimates are identical |
| Desktop self-test (`run_accio.py --self-test`) | passed |
| Web API tests (`test_web_api_110.py`) | included in the suite above; all passed |
| Research workflow + desktop/web equivalence (`test_web_research_equivalence_110.py`) | passed; run 18 times in a row with different random seeds, all passed |
| Project format 2 and corrections (`test_project_corrections_110.py`) | 12 passed |
| Frontend type check and build (`tsc`, `vite build`) | passed |
| Frontend component tests (vitest) | **11 passed** |
| Browser end-to-end against the real server (Playwright, Chromium; `demo/web_e2e.py`) | **17 of 17 steps**, no console or HTTP errors, no request outside 127.0.0.1, nothing in browser storage |
| Launcher self-test from source | 8 of 8 checks |
| Launcher self-test of a **Linux** PyInstaller build (fresh home folder) | 8 of 8 checks, `frozen: true`; single-instance refusal (exit 2) and clean stop also checked |

### Desktop/web equivalence (same synthetic workbook, desktop worker vs web API)
Identical: classification, score, MRN, report ID, measurements and duplicate status of all 301 reports; every
results sheet cell for cell (only *Run date* and the input's folder differ); review sample and privacy items for the
same seed; reviewer 1 and 2 metrics (strict, lenient, design-weighted, κ, disagreements); adjudication ID and reference
labels; learned weights and cross-validation summary.

## 3. Defects found by this verification and fixed

| Defect | Found by | Fix |
|---|---|---|
| After sign-in the page stayed on "Unknown page" (address changed without a hash-change event) | browser e2e | the router is notified after the token is removed |
| A folder containing one unsupported file (`.doc`) was rejected as a whole; the analysis then silently used only the other input | browser e2e | like the desktop app, the file is listed as "Unsupported" and not read (only its name is kept); the page shows a note |
| `.tsv` accepted by the web upload but not read by the engine | review | removed from the accepted types |
| Equivalence test failure when a cross-validation value was undefined (NaN in Python, null in JSON) | repeated test runs | test compares with NaN normalised; no product change |
| Windowed (no console) builds could fail writing logs to a missing stream | review | streams redirected; uvicorn's console logging disabled |

## 4. Performance (synthetic cohorts, in-process API, this container)

`demo/perf_web.py`. Reports per patient: 2–4. Times in seconds.

| Patients | Reports | Analysis | Reports/s | Table (first) | Table page | Search | Sort | Patient | Timeline | Corrected export | Results xlsx | Peak memory* |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 100 | 292 | 0.9 | 328 | 0.010 | 0.006 | 0.007 | 0.007 | 0.004 | 0.004 | 0.06 | 0.2 MB | 69 MB |
| 500 | 1 529 | 4.0 | 383 | 0.021 | 0.044 | 0.016 | 0.017 | 0.004 | 0.004 | 0.29 | 0.7 MB | 88 MB |
| 1 000 | 2 962 | 7.4 | 399 | 0.038 | 0.031 | 0.031 | 0.030 | 0.006 | 0.005 | 0.64 | 1.3 MB | 112 MB |
| 5 000 | 14 925 | 40.8 | 366 | 0.25 | 0.12 | 0.12 | 0.12 | 0.005 | 0.004 | 3.7 | 6.4 MB | 287 MB |
| 10 000 | 30 091 | 98.8 | 305 | 0.64 | 0.26 | 0.26 | 0.26 | 0.007 | 0.006 | 7.3 | 12.8 MB | 571 MB |

\* Peak resident memory of the test process, which ran all sizes in sequence (so each value includes earlier runs'
peak). Upload is a local copy (<0.02 s). Times on a Windows PC will differ.

## 5. Not verified, deferred, limits

* **Windows**: verified in CI only (section 2a). Not tested by hand on a real user PC or a clean machine outside CI,
  and the installers are not code-signed.
* Browsers other than Chromium were not tested.
* The desktop app does not show or edit manual corrections, cannot combine several inputs in one run, and shows
  timelines in Excel only (it keeps corrections when saving a project). These are Accio Web features in 1.10.
* Accio Web has no profile editor and no "also run" extra profiles (use the desktop app).
* Uploads are copied, so large inputs need free space twice while Accio Web runs.
* See `docs/KNOWN_LIMITATIONS.md` and `docs/WEB_SECURITY.md` (what is outside the security boundary).

## 6. Methodology

No classification, extraction, matching, growth, sampling, weighting, labelling, agreement, reference-standard,
adjudication, learning or redaction rule was changed. The equivalence test and the unchanged desktop e2e outputs
support this. Results remain automated, rule-based output for research review. No claim is made of clinical validation,
diagnostic performance, HIPAA compliance or guaranteed de-identification.

## 7. Artifacts

* Code and docs: branch `claude/accio-1.10-web` (local).
* Prebuilt frontend: `accio/web/static/` (committed); source in `web/`.
* Test outputs from this run (container only, not in the repository): browser e2e screenshots and log, desktop e2e
  log, performance JSON, and the Linux frozen self-test JSON, under the session scratchpad.
* Windows installers: none yet (produced by CI after an authorised push).
