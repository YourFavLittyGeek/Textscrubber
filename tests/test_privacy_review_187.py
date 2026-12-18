"""1.8.7 M5: rule-based redaction for reviewer workbooks, clinical content preserved, and a pre-export
privacy review. Synthetic text only. Passing these tests does NOT make any export de-identified."""
import pytest
from openpyxl import load_workbook

from accio.deid import deidentify, deidentify_for_review, privacy_scan
from accio.engine import Result
from accio.export import export_review, review_privacy_preview
from accio.research import sampling_design
from test_integrity_186 import _app, _gui

POL = "exclude_confirmed"


@pytest.mark.parametrize("text,gone", [
    ("Patient name: John Smith. Seen today.", ["John", "Smith"]),
    ("Seen by Dr. Ahmed Hassan in clinic.", ["Ahmed", "Hassan"]),
    ("MRN 98765 on file", ["98765"]),
    ("MRN: 4521", ["4521"]),
    ("Hospital number 00012345", ["00012345"]),
    ("Acc# A12345, accession number RX-99812", ["A12345", "RX-99812"]),
    ("DOB 01/02/1960", ["01/02/1960"]),
    ("Date of birth: 3 March 1948", ["1948"]),
    ("Call 555 123 4567 or +44 20 7946 0958", ["4567", "7946"]),
    ("Contact jd@example.org", ["jd@example.org"]),
    ("Lives at 12 Oak Street, Springfield", ["12 Oak Street"]),
    ("Springfield, IL 62704", ["62704"]),
    ("zip code 90210", ["90210"]),
])
def test_identifiers_removed(text, gone):
    for mode in ({}, {"keep_dates": True}):
        clean = deidentify(text, **mode)[0]
        for g in gone:
            assert g not in clean, (mode, clean)


def test_record_identifiers_removed_anywhere():
    # the report's own MRN (also without leading zeros), accession and name, wherever they appear
    r = Result(report_id="x", source="scan_0098765.txt", text="", score=0, classification="Unlikely",
               requirement_met=True, found={}, hits=[],
               meta={"MRN": "0098765", "Accession": "ACC777", "Patient name": "Jane Roe"})
    t = "Jane was reviewed; ref 98765 and ACC777. Roe family history noted. Jane Roe consented."
    clean = deidentify_for_review(t, r)
    for g in ("Jane", "Roe", "98765", "ACC777"):
        assert g not in clean


def test_bare_name_without_metadata_is_flagged_not_silently_passed():
    t = "John Smith was seen for follow-up."
    assert "John Smith" in deidentify(t)[0]                               # limitation: no pattern for it
    assert ("possible name" in [c for c, _ in privacy_scan(deidentify(t)[0])])  # but a human is told


@pytest.mark.parametrize("text", [
    "A 5.2 x 3.1 mm aneurysm of the left MCA M1 segment, previously 4.8 mm.",
    "Grade 2 Fazekas white matter change; T2 FLAIR hyperintensity in the right frontal lobe.",
    "No microbleeds on SWI. C7 vertebra normal. 67-year-old.",
    "Basilar tip aneurysm 7 mm, Boston criteria 2.0 probable CAA.",
])
def test_clinical_content_preserved(text):
    assert deidentify(text)[0] == text and deidentify(text, keep_dates=True)[0] == text


def test_dates_kept_for_review_and_removed_otherwise():
    t = "Measured 7 mm on 2024-03-01, previously 5 mm on 01/02/2023 and 4 mm on 3 March 2021. DOB 1950-01-01."
    kept = deidentify(t, keep_dates=True)[0]
    assert "2024-03-01" in kept and "01/02/2023" in kept and "3 March 2021" in kept and "1950-01-01" not in kept
    gone = deidentify(t)[0]
    assert "2024-03-01" not in gone and "01/02/2023" not in gone and "1950" not in gone
    assert "7 mm" in gone and "previously 5 mm" in gone


def _cohort():
    def R(src, mrn, cls, date, text):
        return Result(report_id=src, source=src, text=text, score={"Likely": 9, "Unlikely": 0}[cls],
                      classification=cls, requirement_met=True, found={}, hits=[],
                      meta={"MRN": mrn, "Report date": date, "Accession": "ACC" + src, "Patient name": "Mary Major",
                            "Exam": f"MRI head ({mrn})"})
    return [R("a1", "55501", "Likely", "2025-01-01", "Mary Major, MRN 55501. 6 mm left MCA aneurysm. Call 555 222 3333."),
            R("a2", "55501", "Unlikely", "2025-06-01", "Stable 6 mm aneurysm since 2025-01-01. Seen by Dr. Lee."),
            R("b1", "55502", "Unlikely", "2025-02-02", "Normal study. Dr Who reviewed.")]


def _export(tmp_path, deid, action="keep"):
    """1.8.8 F7: every flagged passage needs a decision; here the user keeps each one with a reason (so that the
    text checks below see exactly what the redaction rules alone produce)."""
    from accio.export import review_privacy_items
    res = _cohort()
    by = {r.source: r for r in res}
    s = [by["a1"], by["b1"]]
    d = sampling_design(res, s, {"Likely": 1, "Unlikely": 1}, 1, "patient", POL)
    items = review_privacy_items(s, res, POL, "patient", deid)
    pr = {"decisions": {i["key"]: {"action": action, "reason": "clinically needed (test)"} for i in items},
          "acknowledged_by": "tester"}
    return export_review(s, tmp_path / "rev.xlsx", d, res, POL, deid=deid, privacy_review=pr)


def _flag_rows(k):
    rows = list(load_workbook(k)["Privacy review"].iter_rows(values_only=True))
    i = next(n for n, r in enumerate(rows) if r and r[0] == "Review ID / Report ID shown")
    return rows[i + 1:]


def test_review_export_redacted_with_chronology(tmp_path):
    w, k = _export(tmp_path, deid=True)
    wb = load_workbook(w)
    reps = list(wb["Reports"].iter_rows(min_row=2, values_only=True))
    text = " ".join(str(c) for r in reps for c in r if c is not None)
    for g in ("Mary", "Major", "55501", "555 222 3333", "Lee"):
        assert g not in text, g
    assert "6 mm left MCA aneurysm" in text and "since 2025-01-01" in text       # measurement and interval kept
    assert [r[4] for r in reps][:2] == ["2025-01-01", "2025-06-01"]                 # report dates kept, in order
    about = {r[0]: r[1] for r in wb["About"].iter_rows(values_only=True)}
    assert "NOT certified" in about["Privacy"] and "redaction was applied" in about["Privacy"]
    assert "Privacy review" not in wb.sheetnames
    assert "Privacy review" in load_workbook(k).sheetnames


def test_review_export_as_written_is_labelled_and_flagged(tmp_path):
    w, k = _export(tmp_path, deid=False)
    about = {r[0]: r[1] for r in load_workbook(w)["About"].iter_rows(values_only=True)}
    assert "AS WRITTEN" in about["Privacy"]
    flags = _flag_rows(k)
    cats = {r[1] for r in flags}
    assert "possible name" in cats and "number of 5+ digits" in cats and "date" in cats
    assert all(str(r[0]).startswith("RV-") for r in flags)                          # located by review code


def test_preview_counts():
    res = _cohort()
    by = {r.source: r for r in res}
    off = review_privacy_preview([by["a1"], by["b1"]], res, POL, "patient", deid=False)
    on = review_privacy_preview([by["a1"], by["b1"]], res, POL, "patient", deid=True)
    assert off["reports"] == on["reports"] == 3
    assert sum(on["flags"].values()) < sum(off["flags"].values())


def test_gui_privacy_review_shown_first_and_can_cancel(tmp_path, monkeypatch):
    g = _gui()
    msgs = []
    app = _app(monkeypatch, _cohort(), msgs)
    asked = []
    monkeypatch.setattr(g.messagebox, "askyesno", lambda *a, **kw: asked.append(a[1]) or False)
    monkeypatch.setattr(g.filedialog, "asksaveasfilename", lambda **kw: str(tmp_path / "rev.xlsx"))
    app.make_review_sample()
    assert len(asked) == 1 and "Privacy review" in asked[0] and "not certified" in asked[0].lower()
    assert "ON" in asked[0] and list(tmp_path.iterdir()) == [] and msgs == []   # 1.8.8 Q6: redaction on by default
