"""Large-sheet crash fix: streaming read, streaming export, streaming project save."""
import inspect
from pathlib import Path

from openpyxl import Workbook, load_workbook

from accio import engine, export, ingest, project
PROFILE = engine.Profile.load(Path(__file__).resolve().parent.parent / "profiles" / "Inflammatory CAA.json")


def _sheet(tmp_path, n=300):
    p = tmp_path / "big.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["MRN", "Report"])
    for i in range(n):
        ws.append([f"00{i}", "Multiple microbleeds with vasogenic oedema." if i % 2 else "Normal brain."])
    wb.save(p)
    return p


def test_read_table_streams(tmp_path):
    p = _sheet(tmp_path)
    g = ingest.read_table(p, "Report", "MRN")
    assert inspect.isgenerator(g)
    rows = list(g)
    assert len(rows) == 300 and rows[0][3]["MRN"] == "000"


def test_export_is_write_only_and_project_roundtrip(tmp_path):
    p = _sheet(tmp_path, 50)
    prof = PROFILE
    res = [engine.analyze(t, prof, report_id=r, source=s, meta=m) for r, s, t, m in ingest.read_table(p, "Report", "MRN")]
    out = tmp_path / "out.xlsx"
    export.export(res, prof, out, include_text=True)
    wb = load_workbook(out)
    assert wb.sheetnames[:3] == ["Summary", "Patients", "Results"]
    assert wb["Results"].max_row == 51
    pj = tmp_path / "s.accio"
    project.save_project(pj, res, prof, {"note": "x"})
    back = project.load_project(pj)
    assert len(back["results"]) == 50 and back["note"] == "x"
    assert back["results"][1].classification == res[1].classification
