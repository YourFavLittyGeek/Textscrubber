"""Which analysed reports take part in each research analysis: one rule set for the whole app.

Every research step (patient roll-up, follow-up, cohort counts, review sampling, label matching, weighted
validation, learned weights, the Study summary) calls `eligible()` with the same policy, so they all use the
same reports and their denominators reconcile. Nothing is deleted: excluded reports stay in Results with
their status, and `exclusions()` lists each one with its reason for the export.

Record status (from the duplicate check and the extraction status):
  included              - an ordinary report
  confirmed duplicate   - a copy / earlier version of another report of the SAME patient ("Duplicate" column)
  suspected duplicate   - a textual match that is not proof of a duplicate ("Duplicate check" column)
  incomplete extraction - a document with pages that could not be read
A missing MRN is not an exclusion: the report is its own patient (research.patient_key) and is flagged.

Duplicate policies:
  exclude_confirmed (default)       - confirmed duplicates are left out of research analyses
  exclude_confirmed_and_suspected   - suspected duplicates are left out too
  include_all                       - every report counts (sensitivity analysis)
Incomplete extractions are left out of research analyses unless include_incomplete=True, because a finding
may be on a page that could not be read.
"""
from __future__ import annotations

INCLUDE_ALL = "include_all"
EXCLUDE_CONFIRMED = "exclude_confirmed"
EXCLUDE_CONFIRMED_AND_SUSPECTED = "exclude_confirmed_and_suspected"
POLICIES = (EXCLUDE_CONFIRMED, EXCLUDE_CONFIRMED_AND_SUSPECTED, INCLUDE_ALL)
DEFAULT_POLICY = EXCLUDE_CONFIRMED
POLICY_TEXT = {
    EXCLUDE_CONFIRMED: "confirmed duplicates excluded; suspected duplicates included and flagged",
    EXCLUDE_CONFIRMED_AND_SUSPECTED: "confirmed and suspected duplicates excluded",
    INCLUDE_ALL: "all reports included (duplicates not excluded)",
}

INCLUDED, CONFIRMED_DUP, SUSPECTED_DUP, INCOMPLETE = (
    "included", "confirmed duplicate", "suspected duplicate", "incomplete extraction")

DUP_COL, CHECK_COL = "Duplicate", "Duplicate check"     # same names as followup.py


def is_incomplete(r) -> bool:
    return str(r.meta.get("Extraction status", "")).startswith("partially extracted")


def record_status(r) -> str:
    if r.meta.get(DUP_COL):
        return CONFIRMED_DUP
    if is_incomplete(r):
        return INCOMPLETE
    if r.meta.get(CHECK_COL):
        return SUSPECTED_DUP
    return INCLUDED


def exclusion_reason(r, policy=DEFAULT_POLICY, include_incomplete=False) -> str:
    """'' when the report takes part in research analyses under this policy, else the reason."""
    if policy not in POLICIES:
        raise ValueError(f"unknown duplicate policy: {policy}")
    if r.meta.get(DUP_COL) and policy != INCLUDE_ALL:
        return f"{CONFIRMED_DUP}: {r.meta[DUP_COL]}"
    if r.meta.get(CHECK_COL) and policy == EXCLUDE_CONFIRMED_AND_SUSPECTED:
        return f"{SUSPECTED_DUP}: {r.meta[CHECK_COL]}"
    if is_incomplete(r) and not include_incomplete:
        return f"{INCOMPLETE}: {r.meta.get('Extraction status')}"
    return ""


def eligible(results, policy=DEFAULT_POLICY, include_incomplete=False):
    return [r for r in results if not exclusion_reason(r, policy, include_incomplete)]


def exclusions(results, policy=DEFAULT_POLICY, include_incomplete=False, when=""):
    """Provenance rows for every report left out of research analyses (nothing is deleted)."""
    out = []
    for r in results:
        why = exclusion_reason(r, policy, include_incomplete)
        if why:
            status, _, detail = why.partition(": ")
            kept = detail.rsplit(": ", 1)[-1] if status in (CONFIRMED_DUP, SUSPECTED_DUP) else ""
            out.append({"Report": r.source or r.report_id, "MRN": r.meta.get("MRN", ""),
                        "Accession": r.meta.get("Accession", ""), "Report date": r.meta.get("Report date", ""),
                        "Status": status, "Reason": detail, "Representative report": kept,
                        "Duplicate group": r.meta.get("Duplicate group", ""), "Policy": policy,
                        "Classification (shown in Results)": r.classification, "Processed": when})
    return out


# --------------------------------------------------------------------------- #
# Patient-level endpoint
# --------------------------------------------------------------------------- #
RANK = {"Unlikely": 0, "Possible": 1, "Likely": 2}
HIGHEST, LATEST, EARLIEST = "highest", "latest", "earliest"
ENDPOINT_TEXT = {
    HIGHEST: "highest class across the patient's eligible reports (ever-positive screening)",
    LATEST: "class of the patient's latest dated report",
    EARLIEST: "class of the patient's earliest dated report",
}


def representative(reports, rule=HIGHEST):
    """The report that stands for a patient. HIGHEST (Accio's patient class since 1.0) answers "did this
    patient ever have a report suggesting the finding"; LATEST / EARLIEST answer questions about a time point.
    Ties on HIGHEST go to the higher score, then the earliest report; undated reports sort last in time."""
    from .dates import date_key
    rs = list(reports)
    order = sorted(range(len(rs)), key=lambda i: (date_key(rs[i].meta.get("Report date", "")) == "",
                                                  date_key(rs[i].meta.get("Report date", "")), i))
    if rule == HIGHEST:
        return max((rs[i] for i in order), key=lambda r: (RANK[r.classification], r.score))
    dated = [rs[i] for i in order if date_key(rs[i].meta.get("Report date", ""))]
    if not dated:
        return None
    return dated[-1] if rule == LATEST else dated[0]
