# Research workflow (desktop and web)

The research workflow checks how well a profile's automated result agrees with human review. It works the same in
Accio and Accio Web, because both call the same service functions (`accio/services.py`). Nothing here is a
clinical validation of Accio.

1. **Analyse** the cohort (Import & Process). The duplicates policy you choose (exclude confirmed, exclude confirmed
   and suspected, or include all) decides which reports count in the research analyses. Excluded reports stay in
   the results, marked.
2. **Draw the review sample.** Accio draws a stratified random sample per class (Likely / Possible / Unlikely). The
   unit is the patient when MRNs exist, otherwise the report. The random seed and the inclusion probabilities are
   recorded in the design, so design-weighted estimates can be computed. Before anything is written, you review
   the passages reviewers would see that may contain identifiers. You must decide for each one (redact, edit or
   keep) and give your name.
3. **Reviewer packages.** Each named reviewer gets their own workbook, blinded (review codes, no Accio class). A key
   file links codes to patients and is written apart from the workbooks. Writing is all-or-nothing (transactional).
4. **Load reviewer 1.** The workbook must belong to this design, and its key file must match. Row check codes catch
   rows whose Review ID was moved or sorted on its own. Missing or indeterminate labels never become negative. Words
   instead of 1 / 0 / I are shown with how Accio reads them, and you confirm before loading.
5. **Load reviewer 2 (optional).** Refused if it is the same file, the same copy, the same reviewer, another design or
   another key. Agreement is shown: 3-category and binary κ, positive and negative agreement, prevalence and bias
   notes, and the list of disagreements.
6. **Reference standard.** With two reviewers you must choose one: reviewer 1, reviewer 2, agreed labels only, or an
   adjudicated reference (agreed labels plus adjudicated disagreements). There is no silent default.
   Disagreements without adjudication stay unresolved; they are never counted as negative.
7. **Adjudication.** Export the adjudication workbook (review codes only), complete it (status, final label, reason,
   adjudicator, date) and import it. The import is all-or-nothing and verified (same design and units, unchanged
   reviewer labels, row checks). Loading a new reviewer afterwards clears the adjudication and its ID, so a stale
   adjudication can never be applied to other labels.
8. **Metrics.** Strict (Likely = positive) and lenient (Likely + Possible = positive): sensitivity, specificity,
   predictive values, with intervals. Design-weighted estimates are computed where the design allows.
9. **Learn a profile (optional).** New weights are fitted on the labelled units and saved as a new profile; the
   original profile is not changed. A learned profile is never validated on its own training patients: that is refused.
10. **Validation report.** An Excel report with the design, provenance, reference choice, agreement and metrics.

**Manual corrections** (Accio Web) are not part of this workflow. They never change the results used for sampling,
labels, the reference standard, learning or metrics.
