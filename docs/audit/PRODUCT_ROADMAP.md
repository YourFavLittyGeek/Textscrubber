# Product roadmap — 18 recommendations, ranked

Ranking = usefulness × feasibility × impact for **research screening of clinical reports**, which is
Accio's real job. Generic text-cleaning ideas from the brief (e.g. whitespace scrubbing presets) were
dropped because they would change reports, the opposite of what a research instrument should do.

| # | Idea | Problem it solves | How | Value | Complexity | Dependencies | Risks | When |
|---|---|---|---|---|---|---|---|---|
| 1 | **Profile test bench** | Editing a profile can silently break cases that used to work | Store "golden" example sentences with expected status per profile; run them on every save; show a red/green list in the editor | Prevents regressions in your own rules | Low | none | none | **Now** |
| 2 | **Diff between two runs** | "What changed when I edited the profile?" | Compare two `.accio` projects: reports that changed class, with the responsible hit | Makes profile tuning measurable | Low | project files (exist) | none | **Now** |
| 3 | **Editable context cues** | English-only cue lists; site-specific phrases ("not convincingly seen") | Cue lists move into the profile JSON with defaults; editor tab | Multilingual and site adaptation | Medium | engine refactor | Cue edits change validity → covered by #1 | Next |
| 4 | **Active-learning review queue** | Experts label random reports; most of them are easy | Sort the review sample by closeness to the threshold / AI disagreement | 2–4× fewer labels for the same CI width | Medium | research.py | Sampling bias → keep a random arm for unbiased estimates | Next |
| 5 | **Template / list negation** | `No:\n- A\n- B` patterns (L2) | Per-profile option: a bare negation header negates following bullet lines until a blank line | Fixes a common template class | Low | engine | Over-negation → test bench | Next |
| 6 | **Calibrated probability** | Scores are points, not probabilities | Use the learned logistic model to show P(disease) per report with a CI | Easier interpretation, ROC curves | Medium | learn_weights (exists) | Overfitting → require held-out validation | Next |
| 7 | **Cohort timeline per patient** | Patients have many scans; onset date matters | Patients sheet + GUI view: class over time, first Likely, temporal-change labels (exist) | Directly answers "when did CAA-ri start" | Medium | report dates | Date quality | Next |
| 8 | **Abbreviation-aware sentence splitter** | L1/L3 | Small list (Dr., e.g., approx., vs.) + user additions | Fewer false negations | Low | engine | — | Next |
| 9 | **Audit trail / run log** | Reproducibility for papers | Append-only log of runs (hashes, profile SHA, counts) in `%LOCALAPPDATA%` | One-click methods appendix | Low | none | contains no PHI by design | Now |
| 10 | **Batch queue: several profiles in one pass** | Screening for multiple diagnoses | Run N profiles over one read; one column block per profile | Saves hours on large exports | Medium | export layout | Wide sheets | Later |
| 11 | **De-identified export (optional, off)** | Sharing with external collaborators | Optional study-ID mapping kept locally; you asked to keep the MRN, so default off | Data-sharing agreements | Medium | none | Key management | Later (only if you ask) |
| 12 | **Drag-and-drop files** | Faster input | Bundle `tkdnd` | Convenience | Medium (native binary) | tkdnd | Offline install size | Later |
| 13 | **Concept co-occurrence explorer** | Which findings drive Likely? | Matrix of concept pairs vs. label; suggests required groups | Profile design insight | Medium | research.py | — | Later |
| 14 | **Section-weight editor** | Impression bonus is the only section weight | Per-section multipliers in the profile | Flexibility for other report types | Low | engine | Validity → #1 | Later |
| 15 | **pip-audit + signed builds in CI** | Supply chain | Add `pip-audit`, signing secret | Hospital IT approval | Low | your certificate | — | Now (audit step) |
| 16 | **Split gui.py into modules** | 1,750-line file slows every change | One module per page/dialog | Maintainability | Medium | none | Regression → GUI smoke tests | Next |
| 17 | **AI reader: structured disagreement view** | AI vs rules disagreements are the most informative cases | Filter "AI disagrees" in the table + export sheet | Targets expert time | Low | ai.py (exists) | LLM errors: rules stay primary | Next |
| 18 | **Report-type packs** | New users start from a blank profile | Validated starter profiles (e.g. PRES, ARIA-E for anti-amyloid therapy monitoring, cerebral venous thrombosis) | Fast adoption, a timely use case (ARIA) | Medium (needs validation per pack) | clinical input | Unvalidated packs mislead → ship with validation stats | Later |

**On AI**: Accio already has an optional, local-only, quote-verified second reader. More AI is **not**
recommended as a classifier: it is non-deterministic and opaque, and it would weaken reproducibility.
The useful AI work is #4 and #17, which aim expert attention without replacing the auditable rules.
