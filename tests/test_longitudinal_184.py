"""1.8.4: the patient-level reference standard is a longitudinal adjudication of ALL the patient's eligible
reports, not a label on the one report Accio ranked highest. Expected values worked out by hand."""
import pytest
from openpyxl import load_workbook

from accio.engine import Result
from accio.export import ANNOTATION_COL, PATIENT_LABEL_COL, export_review
from accio.research import (DESIGN_ACCIO, REVIEW_ID, collect_labels, label_column_problem, match_labels,
                            provenance, read_design, sampling_design, validate)

SCORE = {"Likely": 9, "Possible": 2, "Unlikely": 0}


def R(src, mrn, cls, date="", **meta):
    m = {k.replace("_", " "): v for k, v in meta.items()}
    if mrn:
        m["MRN"] = mrn
    if date:
        m["Report date"] = date
    return Result(report_id=src, source=src, text=f"text of {src}", score=SCORE[cls], classification=cls,
                  requirement_met=True, found={}, hits=[], meta=m)


def cohort():
    """P1: Unlikely (2025-01), LIKELY (2025-06, Accio's pick), Unlikely (2025-12), Unlikely (2026-03).
    P2: Possible + Unlikely.  P3: Unlikely x2.  P5: Unlikely + confirmed duplicate (Likely).
    P6: Unlikely + suspected duplicate (Possible).  n1 (Likely), n2 (Unlikely): no MRN."""
    return [R("p1c", "P1", "Unlikely", "2025-12-01"), R("p1a", "P1", "Unlikely", "2025-01-01"),
            R("p1b", "P1", "Likely", "2025-06-01"), R("p1d", "P1", "Unlikely", "2026-03-01"),
            R("p2a", "P2", "Possible", "2025-02-01"), R("p2b", "P2", "Unlikely", "2025-08-01"),
            R("p3a", "P3", "Unlikely", "2025-01-05"), R("p3b", "P3", "Unlikely", "2025-04-05"),
            R("p5a", "P5", "Unlikely", "2025-03-03"),
            R("p5b", "P5", "Likely", "2025-03-04", Duplicate="Exact duplicate: p5a"),
            R("p6a", "P6", "Unlikely", "2025-05-05"),
            R("p6b", "P6", "Possible", "2025-07-07", Duplicate_check="Same text, other date: p6a"),
            R("n1", "", "Likely", "2025-01-01"), R("n2", "", "Unlikely", "2025-01-01")]


def build(tmp_path, policy="exclude_confirmed", picks=("p1b", "n1", "p2a", "p6b", "p3a", "n2")):
    res = cohort()
    by = {r.source: r for r in res}
    sample = [by[s] for s in picks]
    per = {c: sum(r.classification == c for r in sample) for c in SCORE}
    d = sampling_design(res, sample, per, 1, "patient", policy)
    path, key = export_review(sample, tmp_path / "review.xlsx", d, res, policy, pseudonymous=False)
    return res, sample, d, path, key


def rows(path, sheet):
    ws = load_workbook(path, read_only=True)[sheet]
    data = list(ws.iter_rows(values_only=True))
    return [dict(zip(data[0], r)) for r in data[1:]]


def test_all_reports_grouped_in_date_order_and_blinded(tmp_path):
    res, sample, d, path, key = build(tmp_path)
    wb = load_workbook(path, read_only=True)
    assert wb.sheetnames == ["Patient labels", "Reports", "Protocol", "About"]
    reps = rows(path, "Reports")
    p1 = [r for r in reps if r["Review ID"] == "P1"]
    assert [r["Report ID"] for r in p1] == ["R:p1a", "R:p1b", "R:p1c", "R:p1d"]     # all 4, by date
    assert [r["Report"] for r in p1] == ["1 of 4", "2 of 4", "3 of 4", "4 of 4"]
    # every report belongs to exactly one patient; no-MRN reports stay alone
    assert [r["Report ID"] for r in reps if r["Review ID"] == "(no MRN) n1"] == ["R:n1"]
    assert len({r["Report ID"] for r in reps}) == len(reps)
    # blinding: nothing of Accio's answer anywhere in the reviewer workbook
    cells = " ".join(str(c) for ws in wb.worksheets for row in ws.iter_rows(values_only=True) for c in row)
    assert not any(w in cells for w in ("Likely", "Possible", "Unlikely", "Score"))
    pl = rows(path, "Patient labels")
    assert [r["Review ID"] for r in pl] == ["P1", "(no MRN) n1", "P2", "P6", "P3", "(no MRN) n2"]   # one row each
    assert {r["Review ID"]: r["Reports to review"] for r in pl}["P1"] == 4
    assert PATIENT_LABEL_COL in pl[0] and ANNOTATION_COL in reps[0]
    # key file keeps the separate record of what was shown
    k = rows(key, "Accio key")
    assert {r["Review ID"]: (r["Accio's highest-ranked report (stratum)"], r["Reports shown to reviewer"])
            for r in k}["P1"] == ("R:p1b", 4)
    assert read_design(key)["Review format"].startswith("longitudinal")


@pytest.mark.parametrize("policy, p5, p6", [
    ("exclude_confirmed", ["R:p5a"], ["R:p6a", "R:p6b"]),
    ("exclude_confirmed_and_suspected", ["R:p5a"], ["R:p6a"]),
    ("include_all", ["R:p5a", "R:p5b"], ["R:p6a", "R:p6b"]),
])
def test_reports_shown_follow_the_duplicate_policy(tmp_path, policy, p5, p6):
    picks = ("p1b", "p5a", "p6a") if policy == "exclude_confirmed_and_suspected" else ("p1b", "p5b" if
                                                                                      policy == "include_all"
                                                                                      else "p5a", "p6b")
    res, sample, d, path, key = build(tmp_path, policy, picks)
    reps = rows(path, "Reports")
    assert [r["Report ID"] for r in reps if r["Review ID"] == "P5"] == p5
    assert [r["Report ID"] for r in reps if r["Review ID"] == "P6"] == p6


def _fill(path, patient, annotations):
    wb = load_workbook(path)
    pl, rp = wb["Patient labels"], wb["Reports"]
    h = [c.value for c in pl[1]]
    for row in pl.iter_rows(min_row=2):
        if row[h.index("Review ID")].value in patient:
            row[h.index(PATIENT_LABEL_COL)].value = patient[row[h.index("Review ID")].value]
    h2 = [c.value for c in rp[1]]
    for row in rp.iter_rows(min_row=2):
        rid = row[h2.index("Report ID")].value
        if rid in annotations:
            row[h2.index(ANNOTATION_COL)].value = annotations[rid]
    wb.save(path)


def _read(path, sheet, id_col, lab_col):
    r = rows(path, sheet)
    return collect_labels((x[id_col], x[lab_col]) for x in r)


TRUTH = {"P1": 0, "(no MRN) n1": 0, "P2": 1, "P6": 0, "P3": 1, "(no MRN) n2": 0}


def test_patient_label_is_the_experts_not_accios(tmp_path):
    res, sample, d, path, key = build(tmp_path)
    # the expert marks P1's Likely report as positive on its own, but concludes NEGATIVE for the patient
    # after reading the later reports (e.g. the finding was not confirmed)
    _fill(path, TRUTH, {"R:p1a": 0, "R:p1b": 1, "R:p1c": 0, "R:p1d": 0})
    labels, info = _read(path, "Patient labels", "Review ID", PATIENT_LABEL_COL)
    assert labels["P1"] is False and info["conflicting"] == 0 and len(labels) == 6
    prov = provenance(read_design(key), res, "exclude_confirmed", labels, d["Design ID"])
    assert prov["verified"], prov["reasons"]
    v = validate(res, labels, REVIEW_ID, "exclude_confirmed", DESIGN_ACCIO, prov)
    m = dict((r.meta.get("MRN") or r.source, t) for r, t in match_labels(res, labels, REVIEW_ID))
    assert m["P1"] is False                                     # one label per patient, the expert's
    # Strata (patients): Likely P1, n1; Possible P2, P6; Unlikely P3, P5, n2 -> eligible 2 / 2 / 3, sampled 2/2/2
    assert v["cohort"] == {"Likely": 2, "Possible": 2, "Unlikely": 3}
    assert v["weights"] == {"Likely": 1.0, "Possible": 1.0, "Unlikely": 1.5}
    s = v["strict_w"]
    # Likely = positive: P1 F -> FP 1, n1 F -> FP 1; P2 T -> FN 1; P6 F -> TN 1; P3 T -> FN 1.5; n2 F -> TN 1.5
    assert (s["TP"], s["FP"], s["FN"], s["TN"], s["N"]) == (0, 2, 2.5, 2.5, 7)
    assert s["Specificity"][0] == pytest.approx(2.5 / 4.5)
    l_ = v["lenient_w"]
    # Likely or Possible: FP P1, n1, P6 = 3; TP P2 = 1; FN P3 1.5; TN n2 1.5
    assert (l_["TP"], l_["FP"], l_["FN"], l_["TN"]) == (1, 3, 1.5, 1.5)
    assert l_["Sensitivity"][0] == pytest.approx(1 / 2.5)
    assert v["eligible patient units"] == 7                     # each patient once


def test_report_annotations_never_become_patient_labels(tmp_path):
    res, sample, d, path, key = build(tmp_path)
    _fill(path, {}, {"R:p1a": 0, "R:p1b": 1, "R:p1c": 0, "R:p1d": 0, "R:n1": 1})
    assert label_column_problem(ANNOTATION_COL)                # refused as a label column
    assert not label_column_problem(PATIENT_LABEL_COL)
    # even if someone reads them by Review ID, P1's annotations disagree -> conflict, left out, never guessed
    labels, info = _read(path, "Reports", "Review ID", ANNOTATION_COL)
    assert "P1" not in labels and info["conflicting"] == 1
    # no patient labels given -> every sampled patient is reported as missing; no weighted estimate
    prov = provenance(read_design(key), res, "exclude_confirmed", {}, d["Design ID"])
    v = validate(res, {}, REVIEW_ID, "exclude_confirmed", DESIGN_ACCIO, prov)
    assert not v["weighted"] and prov["info"]["Sampled cases without a label"] == 6


def test_two_patient_labels_for_one_patient_conflict(tmp_path):
    res, sample, d, path, key = build(tmp_path)
    labels, info = collect_labels([("P1", "1"), ("P1", "0"), ("P2", "1"), ("P2", "1")])
    assert labels == {"P2": True} and info["conflicting"] == 1 and info["repeated"] == 2


def test_missing_label_is_reported_not_weighted(tmp_path):
    res, sample, d, path, key = build(tmp_path)
    labels = {k: bool(v) for k, v in TRUTH.items() if k != "P3"}
    prov = provenance(read_design(key), res, "exclude_confirmed", labels, d["Design ID"])
    v = validate(res, labels, REVIEW_ID, "exclude_confirmed", DESIGN_ACCIO, prov)
    assert not v["weighted"] and v["missing"]["Unlikely"] == 1
