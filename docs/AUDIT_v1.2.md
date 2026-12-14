# Accio v1.2: code audit and roadmap

*Selim Tarabeah, MBBCh · audit of v1.1 (commit 71a9c26) and what changed in v1.2*

## 1. How the audit was done
- I read every module: `engine`, `ingest`, `export`, `gui`, `cli` and the installer scripts.
- I ran 18 adversarial radiology phrasings through the engine (negation scope, pseudo-negation, family history, hedging, headers, acronyms).
- I benchmarked the engine on 5,000 and 20,000 synthetic reports.
- I probed the Excel export with hostile input (text beginning with `=`).

## 2. Findings in v1.1

| # | Area | Finding | Severity | Status in v1.2 |
|---|------|---------|----------|----------------|
| 1 | Engine | "**No change** in the vasogenic edema" was scored as **negated**. Pseudo-negation was not handled, so stable findings were lost. | High (false negatives) | Fixed: pseudo-negation list; the mention counts as *historical* |
| 2 | Engine | "Father had cerebral amyloid angiopathy" scored points for the patient. There was no check of **who** had the finding. | High (false positives) | Fixed: experiencer detection; scores 0 |
| 3 | Engine | "Microbleeds**: negative**" was **affirmed**. The colon ended the negation scope before the value. | High | Fixed: values after a colon are checked; *negative / none* added |
| 4 | Engine | "IMPRESSION" on its own line, without a colon, was not recognised as a section, so the impression weighting was lost. | Medium | Fixed |
| 5 | Engine | "Likely represents…" was halved, the same as "possible". Hedges were not graded. | Medium (calibration) | Fixed: two certainty levels (probable ×0.75, possible ×0.5) |
| 6 | Engine | The acronym `cSS` matched the ordinary word "css". | Low | Fixed: mixed-case acronyms are case-sensitive |
| 7 | Engine | "**Not only** edema but also…" was negated. | Low | Fixed |
| 8 | Export | **Formula injection**: report text starting with `=` was written as a live Excel formula (data-integrity and security risk). | High | Fixed: every cell is forced to text |
| 9 | Export | The version was hard-coded as "v1.1", the Evidence sheet had no MRN or accession, and the header colour didn't match the brand. | Low | Fixed |
| 10 | GUI | The worker thread called Tk directly (`after()` from a background thread). Tk isn't thread-safe, so this could crash on big runs. | Medium | Fixed: queue polled on the UI thread |
| 11 | Research | There was no way to measure accuracy. The README asked for validation, but the app couldn't do it. | High (publishability) | Added: **Validate** page |
| 12 | Research | Results were per report only. Studies need **per patient** results (one MRN can have many MRIs). | High | Added: **Patients** sheet |
| 13 | Research | There was no provenance: you couldn't prove which input file and profile produced a result. | Medium | Added: **Run info** sheet with SHA-256 hashes |
| 14 | Quality | There were no automated tests. | Medium | Added: 17 regression tests (`python -m unittest discover tests`) |
| 15 | Speed | Every report ran the full sentence × concept loop. | Low | Added a pre-filter: 20,000 reports (10 % positive) in **4.4 s** |

## 3. What v1.2 adds

**Validate page (closes the research loop).**
1. *Create a blinded review sample*: a stratified random sample (50 Likely, 50 Possible, 100 Unlikely, fixed seed 2026), shuffled. Accio's answer is in a hidden sheet, so the reviewer is blinded.
2. *Load the expert labels*: match by MRN or accession number. Labels can be written as 1/0, yes/no or positive/negative.
3. Accio then shows sensitivity, specificity, PPV and NPV with **Wilson 95 % CIs**, **Cohen's κ** and a confusion matrix, at two operating points: *Likely only* and *Likely + Possible*.
4. *Save validation report* writes three sheets: the metrics, a **score cut-off table** (sensitivity and specificity at every score, for choosing thresholds), and a **Disagreements** sheet with the evidence for each case, for error analysis.

**Patients sheet.** One row per MRN. It shows the highest classification across the patient's reports, how many reports were Likely or Possible, and the **first Likely date and accession** (useful for incidence and time-to-diagnosis studies).

**Run info sheet.** It records:
- the Accio version and run date;
- SHA-256 hashes of the input file and of the profile;
- the column mapping;
- the context multipliers.

Together these make the result reproducible and auditable.

## 4. Recommendations for later versions (not built yet)

**Methods / accuracy**
1. **Local language-model second reader** (for example a small model running on the PC through Ollama): it would re-read only the *Possible* reports and give a structured yes/no with a quoted sentence. Nothing would leave the hospital, and it would target exactly the reports where rules are weakest.
2. **Learned weights from the validation set**: logistic regression on concept presence, giving data-driven weights and thresholds. The profile would then cite "weights derived from n = 200 labelled reports".
3. **Spelling tolerance**: fuzzy matching for typos ("microhemmorhage") with a distance limit.
4. **Temporal reasoning**: separate *new*, *increased*, *stable* and *resolved* findings, for natural-history studies.
5. **Inter-rater module**: two reviewers label the same sample, and Accio reports reviewer–reviewer κ next to Accio–reviewer κ.

**Workflow**
6. **Profile library and sharing**: a signed profile file (`.accio.json` with a hash) that colleagues can import, and a list of community profiles (PRES, RCVS, MS activity, incidental aneurysm…).
7. **Saved projects**: keep each run (results, labels, notes) as a project file that can be reopened later without re-running.
8. **De-identification on export**: an option to replace MRNs with study IDs and keep the key file separate.
9. **Cohort chart**: classifications per year or month from the report date, as a plot inside the app.

**Engineering**
10. A real `Accio.exe` plus an MSI/Inno Setup installer, with code signing, so the app is trusted by hospital IT.
11. Continuous integration (GitHub Actions) running the test suite on Windows for every change.
12. Streaming spreadsheets row by row for files with more than 500k rows (to limit memory use).
