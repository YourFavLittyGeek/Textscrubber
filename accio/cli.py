"""Command line: python -m accio <folder|sheet.xlsx> -p profile.json -o results.xlsx"""
import argparse
from pathlib import Path

from .engine import Profile, analyze, analyze_many
from .pipeline import guard_incomplete, prepare_reports
from .export import export
from .research import sha256_file


def main():
    ap = argparse.ArgumentParser(prog="accio", description="Search reports for a diagnosis profile.")
    ap.add_argument("input", help="folder of reports, or .xlsx/.csv with one report per row")
    ap.add_argument("-p", "--profile", required=True, help="profile .json file")
    ap.add_argument("-o", "--output", default="Accio results.xlsx")
    ap.add_argument("--text-col", help="spreadsheet column with report text")
    ap.add_argument("--id-col", help="spreadsheet column with report/patient ID")
    ap.add_argument("--accession-col")
    ap.add_argument("--date-col")
    ap.add_argument("--sheet")
    ap.add_argument("--exam-col", help="exam / study name column (for --exam-contains)")
    ap.add_argument("--also-text", action="append", default=[], help="another text column to search (repeatable)")
    ap.add_argument("--keep", action="append", default=[], help="column copied into the export (repeatable)")
    ap.add_argument("--header-row", type=int, default=1, help="row with the column names (0 = none)")
    ap.add_argument("--date-from")
    ap.add_argument("--date-to")
    ap.add_argument("--exam-contains", help="comma-separated words; keep reports whose exam name has any")
    ap.add_argument("--duplicates", choices=["mark", "remove", "keep"], default="mark",
                    help="mark (default) keeps every report and labels duplicates; remove moves confirmed ones out")
    ap.add_argument("--research-policy", default="exclude_confirmed",
                    choices=["exclude_confirmed", "exclude_confirmed_and_suspected", "include_all"],
                    help="which duplicates are left out of patient counts, follow-up and validation")
    ap.add_argument("--include-partial", action="store_true",
                    help="classify partially extracted PDFs on their readable pages (default: a partial document "
                         "with no finding is listed as not analysed, never as Unlikely)")
    ap.add_argument("--date-order", choices=["auto", "day-first", "month-first"], default="auto",
                    help="how to read dates like 04/03/2026 (auto: from the column; ambiguous ones are flagged)")
    ap.add_argument("--no-followup", action="store_true", help="skip the follow-up-over-time sheets")
    ap.add_argument("--stable-pct", type=float, default=10.0, help="follow-up: change within this %% is stable")
    ap.add_argument("--pseudonymize", action="store_true",
                    help="replace MRN/accession by codes; the link goes to a separate key file (default: MRN kept)")
    ap.add_argument("--deid", action="store_true", help="de-identify report text in the Excel file")
    ap.add_argument("--also-profile", action="append", default=[], help="another profile to run (repeatable)")
    ap.add_argument("--no-text", action="store_true", help="do not copy full report text into Excel")
    ap.add_argument("--patient-folders", action="store_true",
                    help="folder input: each subfolder is one patient, named by MRN (file names starting with "
                         "a year-first date give the report date)")
    a = ap.parse_args()

    prof = Profile.load(a.profile)
    src = Path(a.input)
    filters = {}
    if not src.is_dir():
        if not a.text_col:
            ap.error("--text-col is required for spreadsheets")
        filters = {k: v for k, v in (("date_from", a.date_from), ("date_to", a.date_to),
                                     ("exam_contains", a.exam_contains)) if v}
    mapping = {} if src.is_dir() else {
        "Report text": a.text_col, "MRN": a.id_col, "Accession": a.accession_col, "Report date": a.date_col,
        "Exam": a.exam_col, "Also search": a.also_text, "Keep": a.keep, "Header row": a.header_row,
        "Filters": filters, "Date order": a.date_order}
    prep = prepare_reports(src, not src.is_dir(), mapping, a.sheet, a.date_order, a.duplicates,
                           patient_folders=a.patient_folders)
    reports, removed, flow = prep.reports, prep.removed, prep.flow
    for p in prep.problems:
        print(f"not analysed: {p['File']}: {p['Status']} {p['Detail']}")
    results = analyze_many(reports, prof)
    for path in a.also_profile:
        xp = Profile.load(path)
        for r, rep in zip(results, reports):
            x = analyze(rep[2], xp)
            r.others[xp.name] = {"class": x.classification, "score": x.score}
    results, inc_info = guard_incomplete(results, prep.problems, a.include_partial)
    prep.info.update(inc_info)
    flow["unreadable"] = len(prep.problems)
    run_info = {"Input": str(src), "Input type": "folder of files" if src.is_dir() else "spreadsheet",
                "Input SHA-256": sha256_file(src), "Sheet": a.sheet or "", "Run from": "command line",
                "Column mapping": "" if src.is_dir() else
                f"Report text = {a.text_col}, MRN = {a.id_col}, Accession = {a.accession_col}, Date = {a.date_col}"}
    run_info.update(prep.info)
    run_info["Duplicate policy (research analyses)"] = a.research_policy
    export(results, prof, a.output, include_text=not a.no_text, run_info=run_info, removed=removed, flow=flow,
           problems=prep.problems,
           deid=a.deid, pseudonymize=a.pseudonymize, stable_pct=a.stable_pct, followup=not a.no_followup)
    counts = {k: sum(r.classification == k for r in results) for k in ("Likely", "Possible", "Unlikely")}
    print(f"{len(results)} reports -> {a.output}   {counts}")
