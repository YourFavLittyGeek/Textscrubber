"""Dates and document extraction (v1.8 audit): no silent guesses, no failed file analysed as a report."""
from pathlib import Path

import pytest
from openpyxl import Workbook

from accio import engine, ingest
from accio.dates import AMBIGUOUS, AUTO, DMY, INVALID, MDY, MISSING, OK, SERIAL, detect_order, \
    normalize_report_dates, parse_date
from accio.pipeline import prepare_reports

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("raw,order,expected", [
    ("04/03/2026", AUTO, ("", AMBIGUOUS)),
    ("04/03/2026", DMY, ("2026-03-04", OK)),
    ("04/03/2026", MDY, ("2026-04-03", OK)),
    ("15/03/2026", AUTO, ("2026-03-15", OK)),
    ("15/03/2026", MDY, ("", INVALID)),           # contradicts the chosen format: flagged, not flipped
    ("03/15/2026", AUTO, ("2026-03-15", OK)),
    ("03/15/2026", DMY, ("", INVALID)),
    ("2026-03-04", AUTO, ("2026-03-04", OK)),
    ("2026-03-04 14:30", AUTO, ("2026-03-04 14:30", OK)),
    ("45123", AUTO, ("2023-07-16", SERIAL)),
    ("", AUTO, ("", MISSING)),
    ("31/02/2026", DMY, ("", INVALID)),
    ("not a date", AUTO, ("", INVALID)),
])
def test_parse_date(raw, order, expected):
    assert parse_date(raw, order) == expected


def test_column_order_detection():
    assert detect_order(["04/03/2026", "15/03/2026"]) == DMY
    assert detect_order(["04/03/2026", "03/15/2026"]) == MDY
    assert detect_order(["04/03/2026", "05/06/2026"]) is None
    assert detect_order(["15/03/2026", "03/15/2026"]) == "conflict"


def test_mixed_column_is_flagged_not_guessed():
    reps = [("a", f"s{i}", "t", {"Report date": d}) for i, d in enumerate(["04/03/2026", "15/03/2026", "03/16/2026"])]
    out, info = normalize_report_dates(reps)
    st = [r[3]["Date status"] for r in out]
    assert st[0] == AMBIGUOUS and out[0][3]["Report date"] == "04/03/2026"
    assert all("mixes" in x for x in st[1:])
    assert "both day-first and month-first" in info["Date format"]


def test_native_excel_dates_preserved(tmp_path):
    from datetime import datetime
    p = tmp_path / "d.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["MRN", "Date", "Report"])
    ws.append(["1", datetime(2026, 3, 4), "Aneurysm 4 mm."])
    ws.append(["1", 45123, "Aneurysm 5 mm."])
    wb.save(p)
    prep = prepare_reports(p, True, {"MRN": "MRN", "Report date": "Date", "Report text": "Report"})
    assert [r[3]["Report date"] for r in prep.reports] == ["2026-03-04", "2023-07-16"]
    assert prep.reports[1][3]["Date status"] == SERIAL


def _pdf(path, text=None, password=None):
    from pypdf import PdfWriter
    w = PdfWriter()
    w.add_blank_page(200, 200)
    if text:
        # a minimal text layer
        from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
        page = w.pages[0]
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"):
                                 NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject(
            {NameObject("/F1"): w._add_object(font)})})
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 10 Tf 10 100 Td ({text}) Tj ET".encode())
        page[NameObject("/Contents")] = w._add_object(stream)
    if password:
        w.encrypt(password)
    with open(path, "wb") as fh:
        w.write(fh)


def test_failed_and_scanned_documents_are_never_classified(tmp_path):
    (tmp_path / "good.txt").write_text("IMPRESSION: CAA-related inflammation with vasogenic edema.")
    (tmp_path / "empty.txt").write_text("   ")
    (tmp_path / "broken.docx").write_bytes(b"not a zip file")
    (tmp_path / "image.png").write_bytes(b"\x89PNG")
    _pdf(tmp_path / "scan.pdf")                                     # pages without a text layer
    _pdf(tmp_path / "locked.pdf", text="Microbleeds present in the left lobe.", password="secret")
    _pdf(tmp_path / "typed.pdf", text="Microbleeds present in the left parietal lobe.")
    prep = prepare_reports(tmp_path, False)
    assert sorted(r[1] for r in prep.reports) == ["good.txt", "typed.pdf"]
    status = {p["File"]: p["Status"] for p in prep.problems}
    assert status == {"broken.docx": ingest.FAILED, "empty.txt": ingest.EMPTY, "image.png": ingest.UNSUPPORTED,
                      "locked.pdf": ingest.PASSWORD, "scan.pdf": ingest.SCANNED}
    assert prep.flow["unreadable"] == 5 and prep.flow["rows"] == 7
    assert all("not analysed" in s for s in status.values())
    with pytest.raises(ValueError):
        ingest.read_text_file(tmp_path / "broken.docx")
    good = [r for r in prep.reports if r[1] == "good.txt"][0]
    assert engine.analyze(good[2], engine.Profile.load(ROOT / "profiles" / "Inflammatory CAA.json")).score > 0
    assert len(good[3]["File SHA-256"]) == 64


def test_folder_duplicate_files_found_by_content(tmp_path):
    (tmp_path / "a.txt").write_text("Report body.")
    (tmp_path / "copy of a.txt").write_text("Report body.")
    prep = prepare_reports(tmp_path, False)                          # default: mark, keep both
    assert len(prep.reports) == 2
    assert any(r[3].get("Duplicate", "").startswith("Identical file") for r in prep.reports)
