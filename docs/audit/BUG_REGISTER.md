# Bug register — v1.4 audit

All defects were **reproduced before fixing**. The reproduction is the regression test named in the last
column (`tests/test_regressions_v14.py`, run with `python -m unittest discover -s tests`). The "Expected"
column gives the expected behaviour.

| ID | Sev | File · function | Defect (reproduction) | Root cause | Fix | Expected | Test |
|---|---|---|---|---|---|---|---|
| B01 | P1 | engine · `_sections` | Report with CR-only line endings (old Mac/HL7 exports): `IMPRESSION` header missed → score 2 instead of 3 | `^` with `re.MULTILINE` recognises `\n` only | Matching view maps `\r`, U+2028/9, U+0085 → `\n` (same length) | Same score as LF/CRLF | `test_B01_*` |
| B02 | P2 | engine · `_sections` | `﻿IMPRESSION:` and `IMPRESSION：` (full-width colon) not recognised as headers | BOM is not whitespace; `：` ≠ `:` | BOM removed in view; full-width `：?,` mapped | Header detected | `test_B02_*` |
| B03 | **P1** | engine · `analyze` | `Vaso​genic edema`, `micro­hemorrhages` (zero-width space, soft hyphen from PDF/Word) → **finding missed** | Regex sees an extra character inside the word | Invisibles removed in the view; an index maps every match back to the original | Found; original text and offsets unchanged | `test_B03_*`, property test |
| B04 | P1 | engine · `term_to_regex` | `micro–hemorrhages` (en dash, non-breaking hyphen) missed | Only ASCII `-` allowed | Unicode hyphens/dashes/minus → `-` in the view | Found | `test_B04_*` |
| B05 | P1 | engine · `SENT_RE`, `UNCERTAIN_RE` | `Is this new? Vasogenic edema is present.` and `http://x.org/a?b=1 vasogenic edema` → *uncertain* (half points) | `?` did not end a sentence; any `?` anywhere was an uncertainty cue | `?` ends a sentence after a word; cue only when standalone (`?CAA`, `edema?`), not inside a URL/code | Affirmed; shorthand still uncertain | `test_B05_*` |
| B06 | P1 | engine · `SCOPE_BREAK` | `No acute infarct is seen and there is vasogenic edema.` → **negated** | 80-character negation window not ended by "there is" | Added `there is/are/was/were` (not followed by *no/not*) and `which` as scope terminators | Affirmed; "and there is no X" still negated | `test_B06_*`, `test_negated_list_*` |
| B07 | P2 | engine · de-duplication | 1 MB report with 20,000 hits: 9.5 s | O(n²) nested-hit check | Single sweep with running max end, O(n log n) | < 1.5 s | `test_B07_*` |
| B08 | **P1** | export · `_safe_row` | 1,000 reports: 13 s, growing quadratically (20k rows effectively hangs) | `ws.max_row` rescans the whole sheet after every appended row | Protect only the new row (`_current_row`) | 1,000 rows 0.7 s | `test_B08_*` |
| B09 | **P0** | export | Report containing `\x0b` (Word line break) or `\x01` → `IllegalCharacterError`: **the whole run fails, nothing is saved** | XML 1.0 forbids C0 controls | `_clean`: each illegal char → space (same length, highlights stay aligned) | Export succeeds | `test_B09_*` |
| B10 | P2 | export | Reports > 32,000 chars truncated without notice | Silent slice | Explicit "truncated" marker appended | User can see the text is incomplete | `test_B10_*` |
| B11 | P1 | ingest · `read_text_file` | UTF-16 "Unicode text" file → mojibake (`ÿþV\x00a…`), silently analysed as garbage | Fallback to latin-1 always "succeeds" | `decode_bytes`: BOM detection (UTF-8/16/32), BOM-less UTF-16 heuristic, strict UTF-8, then cp1252 | Correct text | `test_B11_*`, `test_decode_*` |
| B12 | **P0** | ingest · RTF | Any `.rtf` report → **empty text** (whole document deleted) | Regex `\{\\[^{}]*\}` removed the outer `{\rtf1 …}` group | Real tokeniser: skips font/colour/info groups, decodes `\'e9`, `\uN`, `\par` | Body text with accents | `test_B12_*` |
| B13 | P2 | ingest · CSV | `splitlines()` before `csv.reader` breaks cells at U+2028, `\x0b`, `\x1c`… and drops `\r` | Line splitting outside the CSV parser | `csv.reader(io.StringIO(txt, newline=""))` | Cells intact | `test_B13_*` |
| B14 | P2 | ingest · headers | Two columns named "Report" → always the first is read | `header.index()` | Unique names ("Report (2)") everywhere, including the labels dialog | Second column selectable | `test_B14_*` |
| B15 | **P1** | research · `match_labels` | Validation by MRN: a CAA-ri patient with 4 earlier normal scans = **4 false negatives**; sensitivity understated | Patient-level label applied to every report | With MRN: one row per patient, their highest-ranked report (same rule as the Patients sheet) | Patient counted once | `test_B15_*` |
| B16 | P2 | research | Label file `1234` vs report MRN `001234` → unmatched | Exact string comparison | `norm_id`: strip, drop leading zeros of numeric IDs, case-fold others | Matched | `test_B16_*` |
| B17 | P1 | research · `inter_rater` | Accio-vs-reviewer κ used the **first** report per MRN | `setdefault` | Reuses `match_labels` (best report) | Same rule as validation | `test_B17_*` |
| B18 | P2 | research · `patient_rollup` | CSV dates `04/03/2026` vs `28/02/2026` sorted as text → wrong "First Likely date" | String sort | `date_key` → ISO (dd/mm unless impossible) | Chronological | `test_B18_*` |
| B19 | P1 | ai · `review` | Model answers "yes" with an **empty** quote → kept as "yes" (hallucination guard bypassed) | Guard only ran when a quote existed | "yes" requires a verbatim quote, otherwise "uncertain" | Downgraded | `test_B19_*`, `test_verified_quote_kept` |
| B20 | **P0** | ai | With `HTTP_PROXY` set (common in hospitals), urllib can route the **report text through the proxy** | Default opener honours proxy env vars | Opener with `ProxyHandler({})` and no redirects | Text never leaves the PC | `test_B20_*` (unroutable proxy set) |
| B21 | P2 | gui · `_failed` | AI reader error → AI button stays disabled until restart | No reset on the error path | `_ai_reset()` on failure | Button usable | GUI smoke test |
| B22 | P2 | gui · `ai_review` | No way to stop a long AI run; "Run analysis" could replace results while the AI thread wrote to them | Missing cancel/lock | Second click = stop (uses `review_many(stop=)`); Run disabled while AI runs | Safe | GUI smoke test |
| B23 | P3 | gui · `_sort` | Column sort always descending | No toggle state | Click again to reverse | Toggles | GUI smoke test |
| B24 | P2 | gui · `LabelsDialog` | Same MRN labelled yes in one row and no in another → last row silently wins | dict overwrite | Conflicting IDs left out and counted in the dialog | Transparent | manual (dialog) |
| B25 | P3 | cli | CLI exports had an empty "Run info" (no input hash) | `run_info` not passed | Input SHA-256, mapping, "Run from: command line" | Provenance | CLI run |
| B26 | P2 | export · `export_review` | "Blinded" review file contained Accio's answers in a hidden sheet (one right-click to unhide) | Key stored in the reviewer's workbook | Key written to a separate "… - Accio key (do not share).xlsx" | Reviewer file has no answers | `test_B26_*` |
| S1 | **P0** | gui · autosave (v1.3) | Full report text + MRNs autosaved into `Documents\Accio`, a folder OneDrive often syncs to the cloud | Location choice | Autosave → `%LOCALAPPDATA%\Accio` (old file moved); "Remember last session" switch; switching off deletes it | PHI stays local | GUI smoke test |

## Known limitations (not fixed: behaviour change needs your decision, or an inherent NLP limit)
| ID | Case | Current behaviour | Why left |
|---|---|---|---|
| L1 | `Dr. No reports …` | "No" read as negation | Abbreviation-aware sentence splitting needs a list per language/site |
| L2 | `No:\n- microbleeds\n- edema` | Items after a bare "No:" line are affirmed | Template-specific. Better handled with a "list negation" option per profile (roadmap #5) |
| L3 | `e.g.`, `approx.` | End a sentence | Same as L1 |
| L4 | Typo tolerance | ASCII words only | Non-English profiles would need Unicode word rules plus validation |
| L5 | Context cues | English only | Cue lists are data. Making them profile-editable is roadmap #3 |
