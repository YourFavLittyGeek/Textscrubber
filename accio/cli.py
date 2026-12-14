"""Command line: python -m accio <folder|sheet.xlsx> -p profile.json -o results.xlsx"""
import argparse
from pathlib import Path

from .engine import Profile, analyze_many
from .export import export
from .ingest import read_folder, read_table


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
    ap.add_argument("--no-text", action="store_true", help="do not copy full report text into Excel")
    a = ap.parse_args()

    prof = Profile.load(a.profile)
    src = Path(a.input)
    if src.is_dir():
        reports = read_folder(src)
    else:
        if not a.text_col:
            ap.error("--text-col is required for spreadsheets")
        reports = read_table(src, a.text_col, a.id_col, a.sheet, a.accession_col, a.date_col)
    results = analyze_many(reports, prof)
    export(results, prof, a.output, include_text=not a.no_text)
    counts = {k: sum(r.classification == k for r in results) for k in ("Likely", "Possible", "Unlikely")}
    print(f"{len(results)} reports -> {a.output}   {counts}")
