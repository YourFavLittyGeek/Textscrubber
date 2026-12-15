# Changelog

## 1.4.0 — engineering audit (2026-12-14)
### AI features removed
* The optional local AI second reader (Ollama) is gone: the `ai` module, its button and column, the AI columns in Excel, the installer's Ollama option, the methods sentence and its 8 tests. Accio is now purely rule-based, opens no network connections and needs nothing extra installed. Old project files still open (any AI values in them are ignored).
### Validation corrected for the stratified sample
* Each labelled case is weighted by cohort count / labelled count of its Accio class (inverse-probability weighting). Sensitivity, specificity, PPV and NPV are estimated for the whole cohort, with stratified-bootstrap 95 % CIs (1,000 resamples, seed 2026).
* Validate page: "Correct for sampling" switch (on by default); the confusion matrix shows estimated cohort counts.
* Validation workbook: raw and corrected tables, class weights, and a methods sentence. 5 new tests, including the worked example (sensitivity 97 % uncorrected vs 57 % corrected).
### All-in-one installer
* `Accio-Setup.exe` bundles Python and every package; no separate Python install.
* Optional installer box installs Ollama silently (downloaded from ollama.com). If the download fails, Accio is installed without it.
* Inside Accio: Ollama is started automatically if installed. A missing model can be downloaded with a progress bar (`ai.ensure_running`, `ai.pull`, 3 new tests).
### Fixed: data integrity and privacy
* RTF reports were read as empty text (B12). UTF-16 files were read as garbage (B11). CSV cells were split at Unicode line separators (B13).
* One control character in a report crashed the whole Excel export (B09). Long reports are now visibly marked as truncated (B10).
* The AI reader now ignores system proxies and redirects (B20), and a "yes" requires a verbatim quote (B19).
* The autosave moved out of `Documents` (often cloud-synced) to `%LOCALAPPDATA%\Accio`, with a "Remember last session" switch (S1).
* The review sample no longer contains Accio's answers; the key is written to a separate file (B26).
### Fixed: matching accuracy
* Invisible characters (zero-width, soft hyphen, BOM, bidi marks), Unicode dashes, NBSP, CR-only line endings and full-width punctuation no longer hide findings or headers. The original text and highlight positions are unchanged (B01–B04).
* "?" in a URL or in an earlier question no longer halves a finding's points (B05).
* Negation no longer runs past "and there is …" (B06).
### Fixed: statistics
* Validation by MRN counts each patient once, using their best report (B15). The same applies to inter-rater κ (B17).
* `001234` now matches `1234` (B16). Text dates sort chronologically (B18). Conflicting labels are reported and left out (B24).
### Performance
* Batch analysis is 33 % faster, a huge single report is 13× faster, and Excel export is 19× faster (B07, B08).
### Usability
* Keyboard shortcuts; Enter opens a report; Ctrl+C copies MRNs; sort toggles; the AI reader can be stopped; Run is locked while the AI reads (B21–B23).
* The CLI writes provenance (input SHA-256, mapping) (B25).
### Tests and docs
* 23 → 55 tests, including a property-based Unicode integrity test and a live fake-Ollama test.
* `docs/audit/`: 10 audit documents.

## 1.3.0
AI second reader (local), projects and autosave, learned weights, inter-rater κ, typo tolerance, temporal change, Inno Setup installer and CI.
## 1.2.0
Audit fixes (pseudo-negation, family history, graded certainty, formula injection, thread safety), Validate page, patient roll-up, provenance.
## 1.1.0
Percival design, column mapping, icons, signature, Windows installer.
