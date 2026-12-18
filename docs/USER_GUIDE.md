# Accio 1.9 — User guide

Accio runs on your own computer and sends nothing anywhere. It reads radiology reports (or any free text) and marks each one **Likely**, **Possible** or **Unlikely** for the diagnosis described in a *search profile*. It groups the reports by patient, follows measurements over time, and helps you validate the results against expert labels.

The window follows a study from left to right: **Projects → Import & Process → Explore Cohort → Research & Validation → Export & Reports**. **Test a profile** is a tool for trying one report.

## 1. Install (Windows 10/11)
1. Run `Accio-Setup-1.10.0.exe`. No administrator rights are needed.
   - If Windows says "Windows protected your PC", click *More info → Run anyway* (the installer is not code-signed).
2. Open **Accio** from the Start Menu or the Desktop.
3. Optional check, without a window: `"%LOCALAPPDATA%\Programs\Accio\Accio.exe" --self-test "%USERPROFILE%\Desktop\accio-check.json"`.
   - Exit code 0 means every check passed, including a full run of the built-in demo project.
   - The result is in the JSON file.

To uninstall, use Start Menu → *Uninstall Accio*. Your profiles, settings and key files in `Documents\Accio` are kept.

## 2. Try it on the demonstration project first
`demo/Accio demo project` (in the source folder) contains 160 invented patients:
- `reports_main.xlsx`
- `reports_extra.csv`
- `report_files/`: one folder per patient

`expected_results.csv` lists the expected answer for every report. Use it to learn the workflow before touching real data.

## 3. Projects
- **New project** clears the window for a new study.
- **Save project** writes everything to one `.accio` file, asking where the first time:
  - the results;
  - the run details, including the duplicate policy used by the research analyses;
  - the run summary.
- **Open project…** brings it back exactly as it was.
- With **Remember last session** on (bottom left), Accio reopens where you stopped.
- The page also shows where Accio keeps things:
  - key files (which contain MRNs: keep them private);
  - the last session;
  - your search profiles.

## 4. Import & Process
1. **Search profile.** Choose one, for example *Intracranial aneurysm (example)*. The example profiles are starting points, not validated instruments. Use *Edit* to change terms and weights.
2. **Reports.**
   - **Excel / CSV**: choose the file. The column mapper guesses which column is the MRN, the report text, the accession, the date and the exam. Check them, and add filters (date range, exam name) if needed.
   - **Folder of files** (.txt, .docx, .rtf, .pdf): choose the folder.
     - If it has subfolders, Accio asks whether each subfolder is **one patient named by MRN**. Answer **Yes** only if that is true; otherwise documents are analysed without a patient.
     - A file name starting with a year-first date (`2023-05-01 CTA head.pdf` or `20230501…`) gives the report date. Day-first names such as `03-04-2023` are ambiguous and are not used.
3. **Run.**
   - Choose where to save the Excel results and press **Run analysis**.
   - *Options…* sets how duplicates are handled, the follow-up settings and extra profiles.

**Last run** then tells you plainly:
- **READ**: how many rows or documents were in the input, empty ones skipped, and any left out by your filters.
- **FAILED**: documents that could not be read, with the reason (corrupt, scanned without text, empty, unsupported). They are never counted as negative.
- **ANALYSED**: reports, patients, and the count per class.
- **CHECK**: what needs a person:
  - reports without an MRN;
  - unreadable or missing dates;
  - confirmed and possible duplicates;
  - Possible reports.

## 5. Explore Cohort
- Every analysed report: MRN, accession, date, class, score, source file or row, and the concepts found.
- Filter by class, or search an MRN, accession or concept (Ctrl+F).
- **Double-click** a report to read it with the evidence highlighted: counted, negated, and uncertain or historical.
- Ctrl+C copies the selected MRNs.
- Patient timelines and size follow-up per aneurysm location are in the Excel results (*Patients*, *Follow-up*, *Timeline*).

## 6. Research & Validation
1. **Create review sample…**
   - Draws a random, stratified, blinded sample.
   - Every passage the privacy check flags must be **redacted, edited or kept with a reason**. Redaction is on by default; it is not certified de-identification.
   - Enter the reviewers' names: each reviewer gets their **own** workbook. The key file goes to the keys folder.
2. Each reviewer writes **1**, **0** or **I** (indeterminate) for every patient.
3. **Load labels…**: choose reviewer 1's workbook, then its key file. Then **Load second reviewer…**.
4. **Disagreements for adjudication…**: an adjudicator decides each disagreement in that workbook. Then use **Load adjudication…**.
5. **Reference standard…**: choose reviewer 1, reviewer 2, agreed labels only, or the adjudicated reference.
   - With two reviewers, the validation report cannot be saved until you choose, and the report names your choice.
6. Read the results:
   - sensitivity, specificity, PPV and NPV with 95% CIs, weighted for the sampling ("Correct for sampling");
   - κ between Accio and the reference;
   - the agreement between the reviewers.
   An interval that cannot be estimated says so, with the reason.
7. **Learn weights → new profile** fits a new profile from the labels. Validate it on a *different* sample before reporting it.

## 7. Export & Reports
- **Open Excel results** or **Show in folder**. The Excel results contain:
  - Summary, Patients, Follow-up, Timeline, Results and Evidence;
  - Not analysed, Exclusions;
  - Run info (input checksum, mapping, duplicate policy, where patient and date came from) and Profile used.
- **Save validation report…**: accuracy, agreement, the reference standard and label provenance.
- **Methods paragraph**: a description of the active profile for your paper. Check it and adapt it.

## 8. If something goes wrong
- **"File is open in Excel"**: close it and retry; nothing was partly written.
- **An export interrupted by a crash or power cut** is offered for recovery the next time Accio starts. Nothing is deleted without your choice.
- **A review sample that could not be written** is undone, and the message says why.

## Limitations to keep in mind
- Accio is rule-based. Its accuracy on your reports is unknown until you validate it on your own data. The demo's perfect scores mean nothing for real reports.
- "No new aneurysm" is read as a follow-up phrase (a known aneurysm persists), so it gives Possible rather than Unlikely.
- Timelines are in Excel, not in the window.
- One input (one file or one folder) per run.
- There is no manual correction of classifications in the window yet.
- Scanned PDFs need OCR outside Accio.
