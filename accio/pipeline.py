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


def prepare_reports(src, is_table, mapping=None, sheet=None, date_order=AUTO, dup_mode="mark"):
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
        reports = list(read_folder(src, problems=problems))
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
