"""From input to analysable reports, shared by the desktop app and the command line.

Order matters:
  1. read (spreadsheet rows, or documents with an explicit extraction status),
  2. read the report dates with one format for the whole column (dates.py),
  3. apply date filters (they need step 2), exam filters were applied while reading,
  4. check duplicates (dates are needed to tell a repeat scan from a copy).
Every report left out is counted and, where it matters, listed, so nothing disappears silently.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .dates import AUTO, normalize_report_dates
from .followup import apply_duplicates
from .ingest import keep_report, read_folder, read_table


@dataclass
class Prepared:
    reports: list
    removed: list = field(default_factory=list)       # duplicate reports left out (Remove mode only)
    problems: list = field(default_factory=list)      # documents that could not be analysed
    flow: dict = field(default_factory=dict)          # counts for the patient-flow table
    info: dict = field(default_factory=dict)          # lines for the Run info sheet


def prepare_reports(src, is_table, mapping=None, sheet=None, date_order=AUTO, dup_mode="mark",
                    patient_folders=False):
    mapping = mapping or {}
    skipped, problems = {}, []
    filters = mapping.get("Filters") or {}
    if is_table:
        reports = list(read_table(src, mapping["Report text"], mapping.get("MRN"), sheet,
                                  mapping.get("Accession"), mapping.get("Report date"),
                                  exam_col=mapping.get("Exam"), also_text=mapping.get("Also search", ()),
                                  carry=mapping.get("Keep", ()), header_row=mapping.get("Header row", 1),
                                  filters=filters, skipped=skipped))
    else:
        reports = list(read_folder(src, problems=problems, patient_folders=patient_folders))
    read_count = len(reports) + skipped.get("empty", 0) + skipped.get("filtered", 0) + len(problems)

    reports, date_info = normalize_report_dates(reports, mapping.get("Date order", date_order))
    date_filters = {k: v for k, v in filters.items() if k in ("date_from", "date_to")}
    no_date = 0
    if date_filters:
        kept = []
        for rep in reports:
            if keep_report(rep[3], date_filters):
                kept.append(rep)
            else:
                skipped["filtered"] = skipped.get("filtered", 0) + 1
                no_date += not rep[3].get("Report date", "")[:4].isdigit()
        reports = kept

    reports, removed, dup_counts = apply_duplicates(reports, dup_mode)
    flow = {"rows": read_count, "empty": skipped.get("empty", 0), "filtered": skipped.get("filtered", 0),
            "unreadable": len(problems)}
    info = dict(date_info)
    if not is_table:
        n_mrn = sum(1 for r in reports if r[3].get("MRN"))
        info["Patient identity (folder input)"] = (
            f"one subfolder per patient (folder name = MRN): {n_mrn} of {len(reports)} documents have an MRN"
            if patient_folders else "none: documents are not grouped into patients (no patient folders chosen)")
        info["Report date (folder input)"] = (f"{sum(1 for r in reports if r[3].get('Report date'))} of "
                                              f"{len(reports)} from a year-first date in the file name")
    if no_date:
        info["Excluded by date filter because the date could not be read"] = no_date
    info["Duplicate reports"] = (f"{dup_mode}: " + (", ".join(f"{v} × {k}" for k, v in dup_counts.items())
                                                    or "none found")) if dup_mode != "keep" else "not checked"
    if problems:
        info["Documents not analysed"] = ", ".join(
            f"{n} {s}" for s, n in sorted(_count(p["Status"] for p in problems).items()))
    return Prepared(reports, removed, problems, flow, info)


def _count(items):
    out = {}
    for x in items:
        out[x] = out.get(x, 0) + 1
    return out


INCOMPLETE_UNLIKELY = ("partially extracted: no finding on the readable pages, not classified "
                       "(a finding may be on a page that could not be read)")


def guard_incomplete(results, problems, include_incomplete=False):
    """After analysis. A partially extracted document is never a definitive negative: if Accio found nothing on
    its readable pages it is moved to the Not analysed list (with its extraction detail) instead of being
    reported as Unlikely. If it found something, it stays in Results with a note; it is still left out of the
    research analyses (eligibility.py) unless include_incomplete is set. include_incomplete=True keeps every
    partial document as analysed (an explicit, recorded override). Returns (results, info)."""
    from .eligibility import is_incomplete
    if include_incomplete:
        n = sum(1 for r in results if is_incomplete(r))
        return results, ({"Partially extracted documents": f"{n} classified on their readable pages "
                          "(override chosen by the user)"} if n else {})
    kept, moved, flagged = [], 0, 0
    for r in results:
        if is_incomplete(r):
            if r.classification == "Unlikely":
                problems.append({"File": r.source or r.report_id, "Status": INCOMPLETE_UNLIKELY,
                                 "Detail": r.meta.get("Extraction status", "")})
                moved += 1
                continue
            r.meta["Classification note"] = ("partial extraction: finding seen on readable pages; other pages "
                                             "not read; excluded from research analyses")
            flagged += 1
        kept.append(r)
    info = {}
    if moved or flagged:
        info["Partially extracted documents"] = (f"{moved} not classified (nothing found on readable pages), "
                                                 f"{flagged} kept with a note and excluded from research analyses")
    return kept, info


def run_summary(results, flow=None, problems=(), removed=()):
    """Plain-language account of a run for the screen (1.9): what was read, what was analysed, what failed and
    what needs a person to check. Nothing is hidden: every count that is not zero is listed. Returns lines."""
    from collections import Counter
    from .eligibility import is_incomplete
    from .followup import CHECK_COL, DUP_COL
    from .research import date_key
    flow = flow or {}
    n = len(results)
    mrns = {str(r.meta.get("MRN")).strip().upper() for r in results if str(r.meta.get("MRN") or "").strip()}
    no_mrn = sum(1 for r in results if not str(r.meta.get("MRN") or "").strip())
    dated = sum(1 for r in results if date_key(r.meta.get("Report date", "")))
    bad_date = sum(1 for r in results if str(r.meta.get("Report date") or "").strip()
                   and not date_key(r.meta.get("Report date", "")))
    no_date = n - dated - bad_date
    cls = Counter(r.classification for r in results)
    dup = sum(1 for r in results if r.meta.get(DUP_COL))
    check = sum(1 for r in results if r.meta.get(CHECK_COL) and not r.meta.get(DUP_COL))
    partial = sum(1 for r in results if is_incomplete(r))
    out = [f"READ       {flow.get('rows', n):>6,}  rows / documents in the input"]
    for k, label in (("empty", "empty report text (skipped)"), ("filtered", "left out by your filters")):
        if flow.get(k):
            out.append(f"           {flow[k]:>6,}  {label}")
    if problems:
        out.append(f"FAILED     {len(problems):>6,}  documents could not be read (listed in 'Not analysed'):")
        for st, k in Counter(p["Status"] for p in problems).most_common():
            out.append(f"           {k:>6,}    {st}")
    if removed:
        out.append(f"REMOVED    {len(removed):>6,}  duplicate reports (Remove duplicates is on)")
    out.append(f"ANALYSED   {n:>6,}  reports · {len(mrns):,} patients · Likely {cls.get('Likely', 0):,} · "
               f"Possible {cls.get('Possible', 0):,} · Unlikely {cls.get('Unlikely', 0):,}")
    checks = []
    if no_mrn:
        checks.append(f"{no_mrn:,} report(s) without an MRN: not grouped with any patient")
    if bad_date:
        checks.append(f"{bad_date:,} report(s) with a date that could not be read: left out of timelines")
    if no_date:
        checks.append(f"{no_date:,} report(s) without a date: left out of timelines")
    if dup:
        checks.append(f"{dup:,} confirmed duplicate(s): kept in Results, counted once in patient analyses")
    if check:
        checks.append(f"{check:,} possible duplicate(s) to check (column 'Duplicate check'; identical text in "
                      "different patients is often a template)")
    if partial:
        checks.append(f"{partial:,} partially extracted document(s): excluded from research analyses")
    if cls.get("Possible"):
        checks.append(f"{cls['Possible']:,} Possible report(s): uncertain wording, read them")
    out.append("CHECK      " + ("nothing flagged" if not checks else checks[0]))
    out += ["           " + c for c in checks[1:]]
    return out
