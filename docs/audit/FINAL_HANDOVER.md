# Final handover — Accio v1.4

## Discovered
Accio is a context-aware clinical-text **screener**, not a text scrubber. Its main risks are silent
misclassification and patient-data exposure, not damaged text. The audit found **26 confirmed defects plus
one privacy issue (S1)**. The most serious:
* RTF reports came out empty;
* one stray control character crashed every export;
* invisible characters from PDF/Word hid findings;
* validation by MRN counted patients several times;
* the AI reader could route text through a hospital proxy;
* patient text was autosaved into a folder that may be cloud-synced.

## Fixed and verified
All 26 defects and the privacy issue (S1) are fixed. Each fix was tested, by its own regression test or, for the GUI and CLI items, by a smoke test or manual run. See BUG_REGISTER and TEST_REPORT. The suite has 55 tests, all passing on Python 3.12 and 3.13.

## Improved
* Speed: batch analysis +33 %, Excel export 19× faster, worst-case report 13× faster. All figures were measured against v1.3.
* Usability: keyboard shortcuts, MRN copy, stoppable AI reader, sort toggle, conflict reporting, autosave switch.

## Later decisions
* **AI features removed entirely** at your request (module, GUI, export columns, installer option, tests). Bugs B19–B22 in the register concerned that feature and are now moot.
* Validation statistics are **corrected for the stratified sample** (inverse-probability weights, bootstrap CIs).

## Behaviour changes you should know about
1. **Validation numbers can change** if your label file uses MRNs and patients have several reports. They are now patient-level (one row per patient, best report), which is the correct unit for a patient label. Re-run any validation done with v1.2/v1.3.
2. Findings next to "?" in another sentence or a URL, or after "… and there is", now score full points. A handful of reports may move from Possible to Likely.
3. The review sample is now **two files**: give the reviewer only the first one.
4. The autosave location moved. It is migrated automatically on first start.

## Remaining (not done)
* Not run on Windows here. Please run `Install_Accio.bat` or trigger the GitHub workflow and do a 5-minute check (see TEST_REPORT §4).
* Known NLP limits L1–L5 (abbreviations, bare "No:" lists, English-only cues).
* Roadmap items #1, #2, #9 and #15 are small, high-value next steps.
* `gui.py` should be split into modules before large new features.

## Repository state
* Work is on the local branch **`accio-v1.4-engineering`**, branched from `claude/festive-euler-l0h68q` @ `caeb777`. No user work was overwritten. Files were staged explicitly.
* **Not pushed and not merged**, because your brief said not to push without authorisation.
