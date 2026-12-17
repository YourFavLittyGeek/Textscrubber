"""Command line: python -m accio <folder|sheet.xlsx> -p profile.json -o results.xlsx"""
import argparse
from pathlib import Path

from .engine import Profile, analyze, analyze_many
from .followup import apply_duplicates
from .export import export
from .ingest import read_folder, read_table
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
    ap.add_argument("--duplicates", choices=["remove", "mark", "keep"], default="remove",
                    help="duplicate reports of the same patient (default: remove)")
    ap.add_argument("--no-followup", action="store_true", help="skip the follow-up-over-time sheets")
    ap.add_argument("--stable-pct", type=float, default=10.0, help="follow-up: change within this %% is stable")
    ap.add_argument("--deid", action="store_true", help="de-identify report text in the Excel file")
    ap.add_argument("--also-profile", action="append", default=[], help="another profile to run (repeatable)")
    ap.add_argument("--no-text", action="store_true", help="do not copy full report text into Excel")
    a = ap.parse_args()

    prof = Profile.load(a.profile)
    src = Path(a.input)
    if src.is_dir():
        reports = read_folder(src)
    else:
        if not a.text_col:
            ap.error("--text-col is required for spreadsheets")
        filters = {k: v for k, v in (("date_from", a.date_from), ("date_to", a.date_to),
                                     ("exam_contains", a.exam_contains)) if v}
    skipped = {}
    if not src.is_dir():
        reports = read_table(src, a.text_col, a.id_col, a.sheet, a.accession_col, a.date_col, exam_col=a.exam_col,
                             also_text=a.also_text, carry=a.keep, header_row=a.header_row, filters=filters,
                             skipped=skipped)
    reports = list(reports)
    flow = {"rows": len(reports) + sum(skipped.values()), **skipped}
    reports, removed, dup_counts = apply_duplicates(reports, a.duplicates)
    results = analyze_many(reports, prof)
    for path in a.also_profile:
        xp = Profile.load(path)
        for r, rep in zip(results, reports):
            x = analyze(rep[2], xp)
            r.others[xp.name] = {"class": x.classification, "score": x.score}
    run_info = {"Input": str(src), "Input type": "folder of files" if src.is_dir() else "spreadsheet",
                "Input SHA-256": sha256_file(src), "Sheet": a.sheet or "", "Run from": "command line",
                "Column mapping": "" if src.is_dir() else
                f"Report text = {a.text_col}, MRN = {a.id_col}, Accession = {a.accession_col}, Date = {a.date_col}"}
    run_info["Duplicate reports"] = f"{a.duplicates}: " + (", ".join(f"{v} {k.lower()}" for k, v in
                                                                      dup_counts.items()) or "none found")
    export(results, prof, a.output, include_text=not a.no_text, run_info=run_info, removed=removed, flow=flow,
           deid=a.deid, stable_pct=a.stable_pct, followup=not a.no_followup)
    counts = {k: sum(r.classification == k for r in results) for k in ("Likely", "Possible", "Unlikely")}
    print(f"{len(results)} reports -> {a.output}   {counts}")
