"""Build the synthetic Accio demonstration project.  python demo/make_demo_project.py [OUTPUT_FOLDER]

Everything is invented (seeded, reproducible): no real patient, report or identifier. 160 patients, about 420
reports, in four inputs that use every import route:

  1 reports_main.xlsx        patients D1001-D1100, a hospital-style export (one row per report)
  2 reports_extra.csv        patients D1101-D1130, a CSV export with day-first dates and some problems
  3 report_files/            patients D1131-D1160, one subfolder per patient, .txt .docx .rtf .pdf documents
                             plus files that must fail (corrupt PDF, scanned PDF, empty, unsupported)
  4 expected_results.csv     the truth for every report: finding (P positive, N negative, I indeterminate,
                             H treated aneurysm in the history), size, location, and why it is there

Deliberate problems: duplicate reports (exact copies, same accession), missing MRN, ambiguous dates (03/04/2021),
impossible dates (31/02/2021), blank report text, negation, uncertainty, history-only mentions, growing and stable
aneurysms followed over time, invalid sizes ("mm" without a number), and unreadable files.
"""
from __future__ import annotations

import csv
import random
import sys
from datetime import date, timedelta
from pathlib import Path

SEED = 20261218
SIDES = ("left", "right")
SITES = (("MCA bifurcation", "MCA"), ("ACOM", "ACOM"), ("PCOM", "PCOM"), ("basilar tip", "Basilar tip"),
         ("ophthalmic segment of the ICA", "ICA"))
EXAMS = ("CTA head", "MRA head", "DSA cerebral")

NEG = ("No intracranial aneurysm is identified.",
       "No aneurysm. Normal circle of Willis.",
       "There is no evidence of an intracranial aneurysm or vascular malformation.",
       "Infundibulum at the origin of the right PCOM; no aneurysm.",
       "Normal intracranial arteries. No aneurysm, stenosis or occlusion.")
UNC = ("Possible tiny aneurysm versus infundibulum at the {side} PCOM origin; consider dedicated imaging.",
       "Questionable 2 mm outpouching of the {side} MCA bifurcation, may represent a small aneurysm.")
HIST = ("History of clipped ACOM aneurysm in 2015. Clip artefact. No new aneurysm identified.",)
CLIN = ("Headache.", "Follow-up of known findings.", "Family history of aneurysm, screening.", "Dizziness.",
        # invented identifiers a privacy review must catch before reviewers see the text
        "Headache. Referred by Dr. Hannah Okafor, tel 555-0134.",
        "Dizziness. Patient Marta Lindqvist, DOB 04/09/1961, MRN 7734021.")


def pos_text(size, side, site, neck=None):
    s = f"There is a {size:g} mm saccular aneurysm arising from the {side} {site}." if site not in (
        "ACOM", "basilar tip") else f"There is a {size:g} mm saccular aneurysm at the {site}."
    if neck:
        s += f" Neck measures {neck:g} mm."
    return s


def report(exam, clin, body, impression):
    return f"EXAMINATION: {exam}\nCLINICAL: {clin}\nFINDINGS: {body}\nIMPRESSION: {impression}\n"


def build(out: Path):
    rnd = random.Random(SEED)
    out.mkdir(parents=True, exist_ok=True)
    truth, main_rows, csv_rows, files = [], [], [], []
    acc = 500000

    for n in range(1, 161):
        mrn = f"D{1000 + n}"
        kind = rnd.choices(("pos", "neg", "unc", "hist"), (40, 45, 10, 5))[0]
        nrep = rnd.choice((1, 2, 2, 3, 3, 4, 5))
        d0 = date(2018, 1, 1) + timedelta(days=rnd.randrange(0, 1500))
        side, (site, loc) = rnd.choice(SIDES), rnd.choice(SITES)
        size = rnd.choice((3, 4, 5, 6, 7, 8))
        grow = kind == "pos" and rnd.random() < 0.35
        for k in range(nrep):
            acc += 1
            d = d0 + timedelta(days=365 * k + rnd.randrange(0, 60))
            exam, clin = rnd.choice(EXAMS), rnd.choice(CLIN)
            if kind == "pos":
                cur = size + (2 * k if grow else 0)
                neck = rnd.choice((None, 2, 3))
                body, imp = pos_text(cur, side, site, neck), (
                    f"{'Enlarging' if grow and k else 'Stable' if k else 'Saccular'} {cur:g} mm {side} {loc} aneurysm.")
                t, why = "P", ("growing aneurysm" if grow else "aneurysm, stable size") if k else "aneurysm"
            elif kind == "neg":
                body, imp, t, why, cur, neck = rnd.choice(NEG), "No aneurysm.", "N", "negative / negation", None, None
            elif kind == "unc":
                body = rnd.choice(UNC).format(side=side)
                imp, t, why, cur, neck = "Indeterminate; possible small aneurysm.", "I", "uncertainty", None, None
            else:
                body, imp, t, why, cur, neck = HIST[0], "No new aneurysm.", "H", ("treated aneurysm in the history, no new "
                                                                     "one: counts as a known aneurysm"), None, None
            text = report(exam, clin, body, imp)
            row = {"MRN": mrn, "Accession": f"A{acc}", "Exam date": d, "Exam": exam, "Report": text}
            truth.append({"MRN": mrn, "Accession": f"A{acc}", "Date": d.isoformat(), "Expected finding": t,
                          "Expected size (mm)": cur or "", "Location": f"{side} {loc}" if t == "P" else "",
                          "Case": why, "Input": ""})
            if n <= 100:
                main_rows.append(row); truth[-1]["Input"] = "reports_main.xlsx"
            elif n <= 130:
                csv_rows.append(row); truth[-1]["Input"] = "reports_extra.csv"
            else:
                files.append(row); truth[-1]["Input"] = "report_files"

    # ---- deliberate problems in the spreadsheet
    def note(acc_, case, exp="excluded or flagged"):
        truth.append({"MRN": "", "Accession": acc_, "Date": "", "Expected finding": exp, "Expected size (mm)": "",
                      "Location": "", "Case": case, "Input": "reports_main.xlsx"})
    dup = dict(main_rows[3]); main_rows.append(dup)                      # exact duplicate row
    note(dup["Accession"], "exact duplicate of another row (should be flagged/removed, counted once)")
    nomrn = dict(main_rows[10]); nomrn["MRN"] = ""; nomrn["Accession"] = "A999001"; main_rows.append(nomrn)
    note("A999001", "missing MRN (must not be grouped with any patient)", "per report only")
    blank = dict(main_rows[20]); blank["Report"] = ""; blank["Accession"] = "A999002"; main_rows.append(blank)
    note("A999002", "blank report text (counted as empty, not analysed)")
    bad = dict(main_rows[30]); bad["Exam date"] = "31/02/2021"; bad["Accession"] = "A999003"; main_rows.append(bad)
    note("A999003", "impossible date 31/02/2021 (date unreadable; kept, left out of timelines)", "undated")
    inval = dict(main_rows[40]); inval["Accession"] = "A999004"; inval["MRN"] = "D1041"
    inval["Report"] = report("CTA head", "Follow-up.", "There is a mm saccular aneurysm of the left MCA bifurcation.",
                             "Aneurysm, size not stated.")
    main_rows.append(inval)
    note("A999004", "aneurysm with an invalid size ('a mm'): positive, size missing", "P")
    for r in main_rows:
        if isinstance(r["Exam date"], date):
            pass

    from openpyxl import Workbook
    wb = Workbook(); ws = wb.active; ws.title = "Reports"
    ws.append(["Patient MRN", "Accession No", "Exam date", "Exam", "Report text"])
    for r in main_rows:
        ws.append([r["MRN"], r["Accession"], r["Exam date"], r["Exam"], r["Report"]])
    wb.save(out / "reports_main.xlsx")

    # ---- CSV with day-first text dates, including an ambiguous one
    with open(out / "reports_extra.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["MRN", "Accession", "Date", "Modality", "Report"])
        for r in csv_rows:
            w.writerow([r["MRN"], r["Accession"], r["Exam date"].strftime("%d/%m/%Y"), r["Exam"], r["Report"]])
    truth.append({"MRN": "", "Accession": "", "Date": "", "Expected finding": "", "Expected size (mm)": "",
                  "Location": "", "Case": "CSV dates are day-first (dd/mm/yyyy); values like 03/04/2021 are "
                  "ambiguous on their own and must be read with the whole column's order", "Input": "reports_extra.csv"})

    # ---- folder: one subfolder per patient, mixed formats, file name carries the date
    fold = out / "report_files"
    fold.mkdir(exist_ok=True)
    from docx import Document
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    fmts = (".txt", ".docx", ".rtf", ".pdf")
    for i, r in enumerate(files):
        pdir = fold / r["MRN"]; pdir.mkdir(exist_ok=True)
        ext = fmts[i % 4]
        p = pdir / f"{r['Exam date'].isoformat()} {r['Exam']} {r['Accession']}{ext}"
        if ext == ".txt":
            p.write_text(r["Report"], encoding="utf-8")
        elif ext == ".docx":
            doc = Document()
            for line in r["Report"].splitlines():
                doc.add_paragraph(line)
            doc.save(p)
        elif ext == ".rtf":
            body = r["Report"].replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}").replace("\n", "\\par\n")
            p.write_text("{\\rtf1\\ansi\\deff0 {\\fonttbl {\\f0 Arial;}}\\f0\\fs22 " + body + "}", encoding="ascii")
        else:
            c = canvas.Canvas(str(p), pagesize=A4); y = 800
            for line in r["Report"].splitlines():
                c.drawString(50, y, line[:110]); y -= 16
            c.save()
    # exact copy of one document under another name (duplicate file)
    first = sorted(fold.rglob("*.txt"))[0]
    (first.parent / ("copy of " + first.name)).write_bytes(first.read_bytes())
    truth.append({"MRN": first.parent.name, "Accession": "", "Date": "", "Expected finding": "duplicate",
                  "Expected size (mm)": "", "Location": "", "Case": f"identical copy of {first.name}",
                  "Input": "report_files"})
    bad_dir = fold / "D1160"; bad_dir.mkdir(exist_ok=True)
    (bad_dir / "2023-05-01 CTA head corrupt.pdf").write_bytes(b"%PDF-1.4\nthis is not a real pdf\n")
    c = canvas.Canvas(str(bad_dir / "2023-06-01 CTA head scanned.pdf"), pagesize=A4); c.rect(50, 50, 400, 600); c.save()
    (bad_dir / "2023-07-01 empty.txt").write_text("", encoding="utf-8")
    (bad_dir / "2023-08-01 old format.doc").write_bytes(b"\xd0\xcf\x11\xe0 not supported")
    (fold / "undated report without patient folder.txt").write_text(
        report("CTA head", "Headache.", "No intracranial aneurysm is identified.", "No aneurysm."), encoding="utf-8")
    for name, case in (("2023-05-01 CTA head corrupt.pdf", "corrupt PDF: listed as failed, not analysed"),
                       ("2023-06-01 CTA head scanned.pdf", "PDF without text layer: listed as scanned"),
                       ("2023-07-01 empty.txt", "empty file: listed as empty"),
                       ("2023-08-01 old format.doc", "unsupported .doc: listed as unsupported"),
                       ("undated report without patient folder.txt", "no patient folder and no date: analysed, "
                        "not grouped with any patient")):
        truth.append({"MRN": "D1160" if "patient" not in name else "", "Accession": "", "Date": "",
                      "Expected finding": "import failure" if "undated" not in name else "N",
                      "Expected size (mm)": "", "Location": "", "Case": case, "Input": "report_files/" + name})

    with open(out / "expected_results.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(truth[0]))
        w.writeheader(); w.writerows(truth)
    return out, len(main_rows), len(csv_rows), len(files)


if __name__ == "__main__":
    dest = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("Accio demo project")
    o, a, b, c = build(dest)
    print(f"{o}: {a} spreadsheet rows, {b} CSV rows, {c} documents (+ deliberate failures)")
