# Accio v1.10.0

<img src="assets/accio_256.png" width="96" alt="Accio icon">

*Developed by Selim Tarabeah, MBBCh*

*Summon the reports you're looking for.*

Accio searches thousands of radiology reports (or any free text) for the findings of a diagnosis and tells you, for each report, whether that diagnosis is **Likely**, **Possible** or **Unlikely**. It saves the results to a color-coded Excel file. It works for any diagnosis: you describe each one in a **search profile**.

## Install on Windows 11

### Recommended: one-file installer (nothing else to install)
Run **`Accio-Setup-1.10.0.exe`**. There is no published release yet: the installer is built by GitHub Actions for every push to the development branch (*Actions* tab → *Build Windows installer* → the latest run for the development branch → *Accio-Windows* artifact). Artifacts expire after 90 days.
- Python and all components are **built in**, so you don't need to install Python.
- It needs no administrator rights, and adds Desktop and Start Menu shortcuts plus an uninstaller.
- Windows may say "Windows protected your PC" (the file is not code-signed yet). Click *More info → Run anyway*.

### Accio Web (optional, separate program)
Run **`Accio-Web-Setup-1.10.0.exe`** (in the same *Accio-Windows* artifact) to get **Accio Web**: Accio in your browser,
on this computer only. It is independent of the desktop app. See `docs/INSTALL.md` and `docs/WEB_USER_GUIDE.md`.

### Alternative: from the source folder (needs Python)
1. Install **Python 3.10 or newer** from <https://www.python.org/downloads/>. During setup, tick **"Add python.exe to PATH"**.
2. Download this project and unzip it.
3. Double-click **`Install_Accio.bat`**. It:
   - copies Accio to `%LOCALAPPDATA%\Programs\Accio` (no administrator rights needed),
   - installs its components **offline** from the bundled `wheels` folder,
   - creates **Accio** shortcuts, with the Accio icon, on the **Desktop** and in the **Start Menu**.
4. From then on, open Accio from the Desktop icon or the Start Menu. To keep it on the taskbar, right-click the Start Menu entry and choose **Pin to taskbar**.

**Updating:** download the new version and run `Install_Accio.bat` again. Your profiles and settings in `Documents\Accio` are kept.
**Uninstalling:** Start Menu → *Uninstall Accio*.
**Portable use** (no install): double-click `Accio.bat` in the unzipped folder.

## What's new in v1.10.0
* **Accio Web**: a second, independent program that shows Accio in your browser. Everything stays on this computer:
  a small local server (127.0.0.1 only), no internet, no external services. It runs the same rules as the desktop
  app, and the same input gives identical results (tested).
* **Several inputs in one analysis** (Accio Web). Each keeps its source, and duplicates are found across inputs.
* **Patient table and timelines on screen** (Accio Web). Search, filter, evidence, and measurement timelines that say
  how each lesion was matched; uncertain matches are flagged.
* **Manual corrections** (Accio Web), kept apart from Accio's original output, with reviewer, time and reason. They
  are never used for validation or learning.
* **Safer projects.** Automatic backups, a newer format is never overwritten, and unknown sections are kept.
* **Fixes from the 1.10 audit**: a stale adjudication ID could remain after loading new reviewers; it is now cleared.
* Documentation: `docs/INSTALL.md`, `docs/WEB_USER_GUIDE.md`, `docs/DESKTOP_VS_WEB.md`, `docs/DATA_AND_PRIVACY.md`,
  `docs/WEB_SECURITY.md`, `docs/RESEARCH_WORKFLOW.md`, `docs/CORRECTIONS_AND_PROVENANCE.md`,
  `docs/KNOWN_LIMITATIONS.md`, `docs/WEB_ARCHITECTURE.md`.

## What's new in v1.9.0 (working end to end)
* **Organised around a study.** The window now follows the workflow: **Projects** → **Import & Process** → **Explore Cohort** → **Research & Validation** → **Export & Reports**, with **Test a profile** as a tool.
* **Real projects.** New project, Open, Save (to the same file) and Save as. A project keeps the results, the run details (including the duplicate policy used by the research analyses) and the run summary; reopening it gives the same analyses.
* **You see what happened.** After every run: how many rows or documents were read, how many were analysed, how many patients, what failed (and why), and what needs a person to check (no MRN, unreadable or missing dates, possible duplicates, Possible reports).
* **Folders of documents grouped by patient.** If your folder has one subfolder per patient (named by MRN), Accio asks and then groups the documents by patient; a file name that starts with a year-first date (2023-05-01 …) gives the report date. Before 1.9 documents in a folder had no patient and no date, so patient results and timelines were empty.
* **Fixed:** a disk or permission failure while a review sample was being written escaped as an unexplained error; it is now undone and explained. Buttons on the validation page that did not fit (adjudication, reference standard, learning) are visible again.
* **Synthetic demonstration project** (`demo/Accio demo project`, 160 invented patients, ~470 reports in Excel, CSV, Word, RTF, PDF and text, with deliberate problems) and an end-to-end test that drives the real window through the whole workflow (`demo/e2e_workflow.py`). The installed program's `--self-test` now runs the demo end to end.

See `docs/USER_GUIDE.md` for step-by-step instructions.

## What's new in v1.8.8 (research integrity corrective release)
* **Labels stay on their patient.** Every review row carries a row check code. A workbook where only the Review ID column was sorted, or IDs were moved, is refused; sorting whole rows is fine. Review packages made before 1.8.8 must be exported again.
* **One workbook per reviewer.** Each named reviewer gets their own copy. The same file, the same copy or the same reviewer can never be counted as two reviews.
* **Reference standard you choose.** Agreed labels are final (agreed "I" stays indeterminate); disagreements need adjudication or stay unresolved, never negative. Completed adjudication workbooks are imported with the same checks. With two reviewers, the validation report cannot be saved until you choose the reference (reviewer 1, reviewer 2, agreed, adjudicated), and the report names it.
* **Safe, recoverable export.** Temporary and recovery files live in Accio's protected folder, never beside the reviewer's files. An export interrupted by a crash or power cut is offered for recovery at the next start; nothing is deleted without your choice. Key files go to `Documents\Accio\keys` (changeable), with warnings for cloud-synced or shared folders.
* **Privacy review of every flagged passage.** Redaction is on by default for reviewer workbooks. Before the workbook is written you redact, edit, or keep (with a reason) every passage the automated check flags; the decisions are recorded in the key file. Better detection of record numbers, e-mail addresses, phone numbers and PO boxes; technical values such as "Matrix 512 512" are kept. Still not certified de-identification.
* **Strict answers.** Accio review workbooks accept only 1, 0 or I. Other label files may use words only after you confirm how each word is read.
* **Honest intervals.** A confidence interval that cannot express uncertainty (for example zero width) is shown as "not estimable" with the reason.
* **Learned profiles.** A learned profile records which patients it was trained on (as salted hashes) and is never validated on them.
* **Installation check.** `Accio.exe --self-test` checks an installed copy; Windows CI runs it after a silent install.

## What's new in v1.8.7
* **Safe export.** The reviewer workbook and its key file are written together and checked as a pair before either is put in place. Nothing is overwritten without confirmation, and a failure leaves no half-written pair.
* **Second reviewer.** A second reviewer's copy is verified against the same key file and compared over the same patients. You get full agreement tables (positive / negative / indeterminate / missing), kappa with confidence intervals, and a disagreements workbook for a separate adjudication.
* **Honest counts.** Indeterminate, missing and invalid answers are shown separately everywhere and are never counted as negative.
* **Privacy review.** Stronger rule-based redaction is available for reviewer workbooks, and dates are kept for the chronology. Before export, Accio checks the text for remaining possible identifiers and lists them in the key file. Nothing is certified de-identified. See [docs/REVIEWER_GUIDE.md](docs/REVIEWER_GUIDE.md).
* **One label path.** Review codes are translated only through the verified key check, with no fallback.

## What's new in v1.8.6
* **Key file must match the workbook.** Labels with review codes are loaded only together with the key file that was saved with that workbook. They are checked with a mapping digest stored in both files. A key file that is wrong, edited or incomplete is refused, and nothing changes.
* **Export refusals are shown.** If a review sample cannot be created, Accio says why and what to do, and does not report success.
* **Exact sample only.** A review workbook is created only for the exact sample of an unchanged sampling design, with each patient once.

## What's new in v1.8.5
* **Review protocol.** The reviewer workbook has a *Protocol* sheet. It covers the target condition, what counts as positive, negative and indeterminate, an earlier positive followed by a later negative, conflicting reports, and documented versus confirmed findings. It also says that the label is a conclusion drawn from the reports, not an independent diagnosis.
* **Indeterminate labels.** `I` / "indeterminate" are counted separately. They are never treated as negative, and they withhold design weights.
* **Review codes.** The reviewer sees RV-0001… instead of MRNs, accession numbers or file names, and sees no Accio class or score. The crosswalk stays in the key file, and returned labels are matched back exactly. Report text and dates are still shown (optional rule-based de-identification). De-identification is not guaranteed.
* **Dates.** The first and last report dates are chronological (parsed). Ambiguous, invalid and missing dates are not used as endpoints; they are counted.
* **Fails closed.** A patient-level review workbook is refused (with a clear message) when any of the following is missing or does not match the sample: the full results, the duplicate policy, or the cohort.

## What's new in v1.8.4
- **Patient-level review shows the whole patient.** A patient-level review sample used to show only the one report Accio ranked highest, so the expert's label was a judgement of a report Accio had chosen. The review workbook now has a *Patient labels* sheet (one row and one **patient-level reference label** per sampled patient) and a *Reports* sheet with **every eligible report of that patient** (same duplicate policy), in date order, under the same Review ID. Nothing of Accio's answer is shown.
- Each report has an optional *Report annotation* column for the reviewer's notes per report; Accio never reads it as the patient label (the labels dialog refuses that column).
- The key file records which report set Accio's stratum and how many reports the reviewer saw; the sampling design records the review format. Sampling, weights and provenance checks are unchanged: one sampled patient is still one unit.

## What's new in v1.8.3
- **Weights are computed in the unit that was sampled.** In 1.8.2 a patient-level review sample matched on Review ID was weighted with *report* counts (for example 11 Unlikely reports instead of 4 Unlikely patients). The weighting now uses the unit recorded in the verified sampling design, and the eligible counts recorded at sampling must equal the counts recalculated now.
- **Missing labels withhold the weighted estimate.** If any sampled case has no label, the cohort-weighted figures are not given (unweighted results still are), and the validation sheet shows sampled, labelled and unlabelled cases per class. A *nonresponse-adjusted* method exists only as an explicit option (`validate(..., weighting=NONRESPONSE_ADJUSTED)`), with its assumption and best/worst-case bounds; it is not used by default or by the app.
- The validation sheet states eligible reports, eligible patient units, the sampling unit, whether weighting was done, and the exact method.

## What's new in v1.8.2
- **The chosen duplicate policy now reaches every follow-up sheet.** Follow-up, Follow-up findings, Timeline and the class path on the Patients sheet used the default policy whatever you chose; they now use the same policy as the patient counts, Study summary and Exclusions.
- **Review samples carry a Design ID and a Review ID.** Each row of a review sample has a *Review ID* (the MRN, or "(no MRN) <file / row>" for a report without one, which stays its own patient). The key file stores the design ID, a fingerprint of the cohort it was drawn from, the policy, unit, strata, inclusion probabilities, seed and every sampled ID.
- **Weighted estimates only for a verified sample.** Choosing "Accio stratified review sample" now asks for the key file. Cohort-weighted figures are given only if the labels carry the same Design ID, the current results and policy match the fingerprint, and every label is for a sampled case. Otherwise the results are unweighted and the reasons are listed on the validation sheet.
- Validation reports *unmatched labels* and *sampled cases without a label* separately.

## What's new in v1.8.1 (second-pass audit)
- **One rule set for which reports count.** Patient counts, follow-up, the Study summary, the review sample, label matching, weighted validation and learned weights all use the same *duplicate policy* (Options…): *Exclude confirmed* (default), *Exclude confirmed + suspected*, or *Include all*. Excluded reports stay in Results; an **Exclusions** sheet lists each one with its reason, the report it duplicates, the policy and the time.
- **Patient endpoints named.** *Patient classification* is the highest class across the patient's eligible reports (ever-positive screening); the Patients sheet now also gives the *earliest* and *latest* dated report's class, which answer different questions.
- **Duplicate text compared safely in every language.** Arabic, accented and other non-English letters, and decimal points, are kept when comparing texts (earlier versions deleted every non-ASCII letter). An identical file filed under two different MRNs is flagged, not removed.
- **Partially extracted PDFs are never a negative.** A PDF with unreadable pages (damaged, scanned or blank pages are listed by number) that shows no finding on its readable pages goes to *Not analysed*, not Unlikely. One with a finding stays, with a note, but is left out of research analyses. Command line: `--include-partial` to override (recorded in Run info). OCR is not built in.
- **Times are checked.** 2026-03-04 99:99, 12:75, second 60 and offsets beyond ±14:00 are invalid; time zones are accepted but not converted. Reports with a missing, ambiguous or invalid date are left out of the follow-up order and listed.
- **How were the labelled cases chosen?** The labels dialog asks (Accio review sample, external probability sample, consecutive cohort, expert-reviewed cohort, convenience sample, unknown). Cohort-weighted estimates are given **only** for Accio's own review sample; otherwise the figures describe the labelled cases only. The review sample's key file now has a *Sampling design* sheet (unit, strata, eligible and sampled counts, inclusion probabilities, weights, seed, date, policy).
- Labels: IDs are matched ignoring leading zeros; an ID labelled both yes and no is left out.
- CI also runs for pull requests to `main` and to the development branch, uploads test results, and checks that the version numbers agree.

## What's new in v1.8 (audit release)
- **Patients are never merged by accident.** A report without an MRN is its own patient: it is never grouped, de-duplicated or followed up with another report. Its rows show *(no MRN)*.
- **Duplicates are marked by default, not removed.** Only *confirmed* duplicates can be removed: an identical file, the same patient + date + text, an earlier version with the same accession (same patient), or a same-day report contained in a later one. Identical text on another date, in another patient, or with a missing MRN is only flagged in a *Duplicate check* column.
- **Dates are never guessed.** Choose *Dates are: Auto / Day first / Month first* on the column screen. In Auto, a date such as 04/03/2026 that the column does not settle is marked *ambiguous* and excluded from date filters and follow-up order; impossible dates (31/02) are *invalid*. Excel serial numbers are converted. The original value is kept beside the normalised date, with a *Date status* column.
- **Unreadable documents are never classified.** Empty, scanned (image-only), password-protected, unsupported or corrupt files are listed on a *Not analysed* sheet and counted in the patient flow instead of being scored as Unlikely.
- **Context fixes.** "Father had CAA; patient has cSS": the cSS is the patient's. "Cannot exclude" only affects the finding it refers to. A typo is corrected only when one concept is the clear closest match. A term inside a longer term of another concept is listed as evidence with 0 points (scoring unchanged).
- **Validation.** The review sample now takes one report per patient (their highest-ranked), which is the same unit validation uses with MRN labels; validation lists small-number warnings; learned weights report a cross-validated estimate with each patient's reports kept in one fold.
- **Measurements** have a *Measurement evidence* sheet (value, unit, location, where the location came from, the sentence). "1.2 cm aneurysm with a 4 mm neck" now gives 12 mm, not 4.
- **Privacy.** *Run info* lists what identifying data the workbook holds. Optional *pseudonymise* (Options…, or `--pseudonymize`) replaces MRN and accession by codes and writes the link to a separate *linkage key* file; off by default, the MRN stays in the export. Accio does not claim regulatory compliance; check exports before sharing.
- Command line: `--date-order auto|day-first|month-first`, `--duplicates mark|remove|keep` (default mark), `--pseudonymize`; documents that could not be read are printed.
- Development: `pip install -r requirements-dev.txt`, then `python -m pytest tests` (CI runs pyflakes and the full pytest suite).

## What's new in v1.7
- **Each aneurysm followed separately, by artery and side.** In a report such as "Right MCA aneurysm 8 mm, ACOM aneurysm 3 mm and a new left PCOM aneurysm 2 mm", every size is linked to its own location, and the **Follow-up** sheet has one row per aneurysm (e.g. *Left MCA 4 → 6 → 8 mm, Increased*; *ACOM 2 → 2 mm, Stable*; *Right PCOM, new after the first report*).
  - The artery is taken from the same part of the sentence as the size, then from the rest of the sentence, then from the previous sentence ("Aneurysm of the right PCOM. It measures 5 mm.").
  - Sides: left / right / L / R / bilateral, before or after the artery ("MCA bifurcation on the right"). ACOM and the basilar artery have no side.
  - A report that gives no location ("the aneurysm is now 8 mm") is added to the patient's only aneurysm, and "MCA" without a side joins the patient's only MCA aneurysm; both are noted. With several aneurysms it stays separate as *location not stated*, so sizes are never mixed up.
  - Results gets a *… by location* column, Timeline lists each visit's sizes by location, and Patients summarises each aneurysm's trend.
  - The location lists are in the profile file (`locations`, `midline`), so other profiles can follow lesions by site too.

## What's new in v1.6
- **Follow-up over time (any profile).** Each patient's reports are put in date order (the same MRN on different dates). The **Follow-up** sheet gives every measurement's first → last value, change, % change, months between, change per year and a trend: **Increased / Decreased / Stable / Fluctuating**. Examples: did the aneurysm grow, did the glioma get bigger, did the number of microbleeds change. **Follow-up findings** shows each finding as **New / Resolved / Persistent**, with the change words the radiologist used ("increased ×2"); **Timeline** lists every visit with the change since the previous one; **Patients** shows the class path (e.g. *Possible → Likely*).
  - "Stable" means the change is within 10 % of the first value (change it in **Options…**), or within a measurement's own *smallest real change* (e.g. 2 mm for tumour size).
  - Values reported as earlier ones ("now 20 mm, previously 25 mm", "from 25 mm to 20 mm") are not taken as the current size.
  - Counts work too: "5 microbleeds", "two aneurysms" ("multiple" gives no number).
- **Duplicate reports**, checked within each patient (MRNs compared without spaces or leading zeros, so 001234 = 1234):
  - identical text (ignoring case, spacing and punctuation): *exact duplicate*;
  - the same accession number with different text: an edited or addended version, the longest is kept;
  - the same patient and date where one report is contained in the other: an earlier version.
  
  Choose **Mark** (default since 1.8; a *Duplicate* column; not counted per patient), **Remove** (confirmed duplicates only, listed on a *Duplicates removed* sheet) or **Keep all**. The same MRN on a different date is follow-up, never a duplicate.
- **Several profiles in one run** (Options…): each extra profile's class and score in Results, plus a *Profiles compared* sheet.
- **Study summary** sheet: patient flow (rows read → skipped → filtered → duplicates → analysed → patients by class), a characteristics table by patient class (median [IQR]) and a methods paragraph.
- **De-identified export** (Options…): names after titles or labels, dates, phone numbers, e-mails, postcodes and long ID numbers in the report text become [NAME], [DATE]…; the MRN column is kept. Pattern rules cannot catch everything: check before sharing.
- **Suggest terms from examples** (profile editor): from a spreadsheet of labelled reports, shows words and phrases much more common in positive (or negative) reports; tick to add them.
- **Beyond radiology:** a *Radiology report sections* switch (off for pathology, surveys and notes) and example profiles: **Glioma follow-up**, **Pulmonary embolism on CTPA**, **Pathology – malignancy**, **Survey free text – keyword study**. All are starting points that have not been validated.

## What's new in v1.5
- **Large spreadsheets no longer close the app.** Results are written to Excel row by row (50,000 reports: about 530 MB of memory instead of 3.5 GB). Errors are logged to `%LOCALAPPDATA%\Accio\accio.log`.
- **New column-mapping screen.** Every column is shown as a card with its real header, its column letter, how full it is, what it looks like (long text, date, ID-like…) and example values. Pick the role from the card's dropdown, or click a column name in the sheet preview below it (first 50 rows; double-click a cell to read it all).
  - **Column names on row …**: title rows above the table are detected automatically, and you can change the row or choose *none*.
  - **Also search this text**: search several text columns together, e.g. Findings + Impression.
  - **Keep in export**: copy other columns (ward, scanner, referrer…) into the results.
  - **Exam / study name** role and **Only include** filters: a date range and exam-name words (e.g. `MRI brain, MR head`).
  - Warnings before the run (e.g. the report column looks like IDs, rows without MRN), a column search box, and Accio remembers the mapping for each sheet layout.
- **Measurements**: profiles can copy numbers into the results, e.g. aneurysm size in mm (cm converted), ejection fraction %, Fazekas grade. Each measurement takes the number nearest its words; negated mentions are ignored.
- New example profile: **Intracranial aneurysm (example)** — a starting point for a non-CAA question, not validated.

## What's new in v1.4 (engineering audit)
- 22 bugs fixed: RTF and UTF-16 files are read correctly, a stray control character no longer breaks the Excel export, and invisible characters or Unicode dashes no longer hide findings. Validation counts each patient once.
- Validation is **corrected for the stratified review sample**, giving cohort-level sensitivity, specificity, PPV and NPV with bootstrap 95 % CIs.
- Accio is fully rule-based: it needs no network connection and nothing extra to install.
- Faster: Excel export 19×, analysis +33 %.
- Privacy: the last session is stored in `%LOCALAPPDATA%\Accio` (not the cloud-synced Documents folder), with a *Remember last session* switch. The blinded review file no longer contains Accio's answers.
- Shortcuts: Ctrl+O open · Ctrl+R run · Ctrl+S save project · Ctrl+F search · Ctrl+1–4 pages · Enter opens a report · Ctrl+C copies MRNs.
- Full audit in [`docs/audit/`](docs/audit/FINAL_HANDOVER.md).

## What's new in v1.3
- **Projects & autosave** — *Save project / Open project* (`.accio` files); the last session is restored automatically when Accio starts.
- **Learned weights** — on the Research & Validation page, fit concept weights from the expert labels (logistic regression) and save them as a new “(learned)” profile.
- **Inter-rater agreement** — load a second reviewer's labels to get κ between reviewers and against Accio (new sheet in the validation report).
- **Typo tolerance** — misspellings such as “microhemmorhages” are matched and flagged *typo-matched* (switch in the profile editor).
- **Change over time** — new / increased / decreased / stable / resolved is recorded per finding and exported.
- **One-file Windows installer** — `installer.iss` (Inno Setup) and a GitHub Actions workflow that tests, builds `Accio.exe` and `Accio-Setup-1.3.0.exe`.
- MRN stays in every export, as before.

## What's new in v1.2
- **Research & Validation page**: blinded review sample → expert labels → sensitivity, specificity, PPV, NPV (Wilson 95 % CI), Cohen's κ, confusion matrix, score cut-off table and a list of disagreements
- **Patients sheet**: one row per MRN with the highest classification and the first Likely date and accession
- **Run info sheet**: SHA-256 hashes of the input file and the profile, the column mapping, the version and the weights, for reproducibility
- Smarter context:
  - pseudo-negation ("no change in…");
  - family history ("father had…");
  - "X: negative";
  - section headers without a colon;
  - graded certainty (likely ×0.75, possible ×0.5);
  - mixed-case acronyms.
- Report text can no longer become an Excel formula
- Up to ~5× faster on typical cohorts; 17 automated tests (`python -m unittest discover tests`)
- Full audit and roadmap: [docs/AUDIT_v1.2.md](docs/AUDIT_v1.2.md)

## What's new in v1.1
- **Interface uses the Percival design system**: same colour tokens, sidebar, header bar, cards, segmented controls, stat tiles and pills; dark mode by default
- **Light / Dark mode** switch in the sidebar (remembered)
- **Column mapping screen** for Excel/CSV exports: preview your sheet and choose which column is the **MRN** and the **Report text** (required), plus **Accession number** and **Report date** (optional). Accio guesses these automatically and remembers your choice.
- The Excel output starts with MRN · Accession · Report date
- Summary cards, a filter by class, and search by MRN or accession
- **Methods** page with an auto-written Methods paragraph for manuscripts

## Using it

**Batch search → Excel tab**
1. Pick a **search profile**, for example *Inflammatory CAA (CAA-ri)*.
2. Choose your reports in one of two ways:
   - a folder of `.txt`, `.docx`, `.pdf` or `.rtf` files (one report per file), or
   - an Excel or CSV file with one report per row; then pick the text column and the ID column.
3. Choose where to save the Excel output, then press **Accio! Run search**.
4. Double-click any result to read the report with the findings highlighted.

**Try one report tab:** paste a single report to see how it's scored. Use this to fine-tune keywords before running on thousands of reports.

## Search profiles

Press **New**, **Edit** or **Duplicate**. Profiles are saved in `Documents\Accio\profiles` as `.json` files, so you can email them to colleagues.

| Setting | Meaning |
|---|---|
| **Concept** | One finding, with all its wordings, e.g. *Microbleeds* = `microbleed*`, `microhemorrhage*`, `susceptibility foci` |
| **Weight** | Points the concept adds. A negative weight counts against the diagnosis (mimics, alternative diagnoses) |
| `*` | Any ending: `hyperintensit*` matches *hyperintensity* and *hyperintensities* |
| SHORT CAPITALS | `CAA` or `PRES` match only when written in capitals, so they don't hit ordinary words |
| **Thresholds** | Score needed for *Likely* and for *Possible* |
| **Required combinations** | For *Likely*, at least one line must be fully present, e.g. `Microbleeds + White matter edema` |
| **Impression bonus** | Findings stated in the IMPRESSION/CONCLUSION section count more |
| **Measurements** | Optional numbers to copy, one per line: `Name \| words \| unit \| max/min/first`, e.g. `Aneurysm size (mm) \| aneurysm* \| mm \| max`. Leave the unit blank for numbers right after the word (`Fazekas \| Fazekas`) |

### How Accio reads context (not just keyword counting)
- **Negated** findings ("*no* microbleeds", "edema *has resolved*") score **0 points**.
- **Uncertain** findings ("*possible*", "*cannot be excluded*", "?") score **half points**.
- Findings in **clinical history / indication** ("*Rule out* CAA") score half points. That text is the referring doctor's question, not a finding.
- A concept counts **once** per report: its strongest mention.
- Required combinations accept only **confident** mentions, so a report that only says "possible CAA-ri" is classified *Possible*, not *Likely*.

## Excel output
- **Summary**: counts and % per class, how often each concept was found, and a chart.
- **Results**: one row per report with its class (color-coded), score, the concepts found, the key sentences, negated mentions, any measurements and kept columns, and the full report with findings in red (uncertain ones orange, negated ones struck through).
- **Evidence**: one row per keyword hit, for auditing.
- **Profile used**: the exact profile used for the run, for reproducibility (methods sections).

## Command line (optional)
```
python -m accio "C:\reports" -p "profiles\Inflammatory CAA.json" -o results.xlsx
python -m accio reports.xlsx --text-col "Report" --id-col "MRN" -p profile.json -o results.xlsx
python -m accio reports.xlsx --text-col Findings --also-text Impression --id-col MRN --date-col "Exam date" ^
    --exam-col Exam --exam-contains "MRI, MR head" --date-from 2020-01-01 --keep Ward --header-row 3 -p profile.json
python -m accio reports.xlsx --text-col Report --id-col MRN --date-col Date -p "profiles\Glioma follow-up (example).json" ^
    --duplicates remove --stable-pct 10 --also-profile "profiles\Inflammatory CAA.json" --deid
```

## Privacy
Everything runs locally on your PC. No report text is sent anywhere.

Reviewer workbooks are **pseudonymised** (review codes; the key file is kept separately in `Documents\Accio\keys`). Rule-based redaction is on by default, and you decide on every passage the automated check still flags before the workbook is written. They are still **not de-identified**: dates are kept, and redaction cannot find every identifier. Accio makes no HIPAA Safe Harbor or Expert Determination claim. For what is removed, what can remain, and how to handle the key file, see [docs/REVIEWER_GUIDE.md](docs/REVIEWER_GUIDE.md).

## Validating a profile (recommended before research use)
Have an expert label a random sample of about 200 reports. Compare Accio's classification with those labels to get sensitivity and specificity. Then adjust the weights and thresholds in the profile.

The step-by-step workflow is in [docs/REVIEWER_GUIDE.md](docs/REVIEWER_GUIDE.md). It covers creating the review sample, labelling with 1 / 0 / I, a second independent reviewer, agreement statistics and adjudication.
