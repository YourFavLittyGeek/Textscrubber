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
    assert wb.sheetnames[:3] == ["Summary", "Study summary", "Patients"] and "Results" in wb.sheetnames
    assert wb["Results"].max_row == 51
    pj = tmp_path / "s.accio"
    project.save_project(pj, res, prof, {"note": "x"})
    back = project.load_project(pj)
    assert len(back["results"]) == 50 and back["note"] == "x"
    assert back["results"][1].classification == res[1].classification


# ---------------- mapping screen back end (v1.5) ----------------
def _messy(tmp_path):
    p = tmp_path / "messy.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["Neuroradiology export"])
    ws.append([])
    ws.append(["MRN", "Exam date", "Exam", "Findings", "Impression", "Ward"])
    ws.append(["001", "05/03/2021", "MRI Brain", "A 7 x 5 mm aneurysm.", "Small aneurysm.", "Neuro"])
    ws.append(["002", "2019-01-01", "MRI Brain", "Normal.", "", "ED"])
    ws.append(["003", "2022-06-01", "CT Head", "Normal.", "Normal.", "ED"])
    ws.append(["004", "2022-06-01", "MR head", "", "Microbleeds.", "Stroke"])
    ws.append(["005", "2022-06-01", "MR head", "", "", "Stroke"])
    wb.save(p)
    return p


def test_header_row_detection_and_stats(tmp_path):
    rows = ingest.preview_rows(_messy(tmp_path))
    assert ingest.detect_header_row(rows) == 3
    header, data = ingest.split_header(rows, 3)
    assert header[:2] == ["MRN", "Exam date"] and data[0][0] == "001"
    assert ingest.column_stats([r[3] for r in data])["fill"] == 0.6
    h0, _ = ingest.split_header(rows, 0)
    assert h0[0] == "Column A" and ingest.col_letter(27) == "AB"
    g = ingest.guess_mapping(header, data)
    assert g["MRN"] == "MRN" and g["Exam"] == "Exam" and g["Report date"] == "Exam date"


def test_warnings_flag_id_column_as_text():
    header = ["MRN", "Text"]
    data = [["0012345", "x"], ["0012346", "y"]]
    w = ingest.mapping_warnings({"Report text": "MRN", "MRN": "Text"}, header, data)
    assert any("ID-like" in x for x in w)


def test_read_table_extra_text_keep_and_filters(tmp_path):
    from accio.dates import DMY
    from accio.pipeline import prepare_reports
    p = _messy(tmp_path)
    mapping = {"Report text": "Findings", "MRN": "MRN", "Report date": "Exam date", "Exam": "Exam",
               "Also search": ["Impression"], "Keep": ["Ward"], "Header row": 3,
               "Filters": {"date_from": "01/01/2020", "exam_contains": "mri, mr head"}}
    prep = prepare_reports(p, True, mapping, date_order=DMY)
    rows = prep.reports
    assert [r[0] for r in rows] == ["001", "004"]        # 002 too early, 003 is CT, 005 has no text
    assert "IMPRESSION:\nSmall aneurysm." in rows[0][2]
    assert rows[1][2] == "IMPRESSION:\nMicrobleeds." and rows[0][3]["Ward"] == "Neuro"
    assert prep.flow == {"rows": 5, "empty": 1, "filtered": 2, "unreadable": 0}
    assert rows[0][1].endswith("row 4") and rows[0][3]["Report date"] == "2021-03-05"
    assert rows[0][3]["Report date (as written)"] == "05/03/2021"


def test_measurements_and_export_columns(tmp_path):
    prof = engine.Profile.from_dict({
        "name": "Aneurysm", "concepts": [{"name": "Aneurysm", "weight": 3, "terms": ["aneurysm*"]}],
        "measurements": [{"name": "Size (mm)", "near": ["aneurysm*"], "unit": "mm"},
                         {"name": "Fazekas", "near": ["Fazekas"]},
                         {"name": "EF (%)", "near": ["ejection fraction"], "unit": "%", "pick": "first"}]})
    r = engine.analyze("A 7 x 5 mm aneurysm. Second aneurysm 1.1 cm. Ventricle 30 mm. Fazekas grade 2. "
                       "Ejection fraction 55%, previously 40%.", prof)
    assert r.measures == {"Size (mm)": 11, "Fazekas": 2, "EF (%)": 55}
    assert engine.analyze("Nothing to see. Fazekas 1.", prof).measures == {"Fazekas": 1}
    assert engine.Profile.from_dict(prof.to_dict()).to_dict() == prof.to_dict()
    r.meta = {"MRN": "1", "Ward": "Neuro"}
    out = tmp_path / "m.xlsx"
    export.export([r], prof, out)
    ws = load_workbook(out)["Results"]
    head = [c.value for c in ws[1]]
    row = dict(zip(head, [c.value for c in ws[2]]))
    assert row["Size (mm)"] == 11 and row["Ward"] == "Neuro" and row["EF (%)"] == 55


def test_measurement_takes_nearest_number_and_skips_negation():
    p = engine.Profile.load(Path(__file__).resolve().parent.parent / "profiles" / "Intracranial aneurysm (example).json")
    m = engine.analyze("Basilar tip aneurysm measuring 1.2 cm with a 4 mm neck. Lateral ventricles 30 mm.", p).measures
    assert m == {"Largest aneurysm size (mm)": 12, "Aneurysm neck (mm)": 4,
                 "Largest aneurysm size (mm) @ Basilar tip": 12}
    assert engine.analyze("Infundibulum at the PCOM origin, 2 mm, not an aneurysm.", p).measures == {}
