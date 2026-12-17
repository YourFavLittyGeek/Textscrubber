"""1.8.5: written reference-standard protocol, indeterminate labels, pseudonymous review codes with a separate
crosswalk, chronological (not lexical) first/last dates, and a review export that fails closed.
Synthetic data only: these tests check software behaviour, not clinical validity."""
import pytest
from openpyxl import load_workbook

from accio.engine import Result
from accio.export import ANNOTATION_COL, PATIENT_LABEL_COL, REPORT_LABEL_COL, ReviewExportError, export_review
from accio.research import (DESIGN_ACCIO, REVIEW_ID, collect_labels, label_column_problem, provenance,
                            read_design, sampling_design, translate_labels, validate)

SCORE = {"Likely": 9, "Possible": 2, "Unlikely": 0}
POL = "exclude_confirmed"


def R(src, mrn, cls, date="", **meta):
    m = {k.replace("_", " "): v for k, v in meta.items()}
    if mrn:
        m["MRN"] = mrn
    if date:
        m["Report date"] = date
    m.setdefault("Accession", "ACC-" + src)
    return Result(report_id=src, source=src, text=f"text of {src}", score=SCORE[cls], classification=cls,
                  requirement_met=True, found={}, hits=[], meta=m)


def cohort():
    return [R("a1", "MRN111", "Likely", "2025-06-01"), R("a2", "MRN111", "Unlikely", "2025-01-01"),
            R("b1", "MRN222", "Possible", "2025-02-01"), R("b2", "MRN222", "Unlikely", "2025-08-01"),
            R("c1", "MRN333", "Unlikely", "2025-03-03"), R("c2", "MRN333", "Unlikely", "2025-09-03"),
            R("d1", "", "Likely", "2025-01-01")]


def build(tmp_path, picks=("a1", "b1", "c1", "d1"), res=None, **kw):
    res = res or cohort()
    by = {r.source: r for r in res}
    sample = [by[s] for s in picks]
    per = {c: sum(r.classification == c for r in sample) for c in SCORE}
    d = sampling_design(res, sample, per, 1, "patient", POL)
    path, key = export_review(sample, tmp_path / "review.xlsx", d, res, POL, **kw)
    return res, sample, d, path, key


def rows(path, sheet):
    ws = load_workbook(path)[sheet]
    vals = list(ws.iter_rows(values_only=True))
    return [dict(zip(vals[0], v)) for v in vals[1:]]


def all_text(path):
    return " ".join(str(c) for ws in load_workbook(path).worksheets for r in ws.iter_rows(values_only=True)
                    for c in r if c is not None)


# --- protocol ---------------------------------------------------------------------------------------------
def test_protocol_sheet_in_reviewer_workbook(tmp_path):
    _r, _s, _d, path, _k = build(tmp_path)
    wb = load_workbook(path)
    assert "Protocol" in wb.sheetnames
    text = all_text(path).lower()
    for must in ("indeterminate", "positive", "negative", "earlier", "conflict", "confirm", "independent",
                 "exclude_confirmed"):
        assert must in text, must


# --- indeterminate ----------------------------------------------------------------------------------------
def test_indeterminate_never_negative_and_withholds_weights(tmp_path):
    labels, info = collect_labels([("A", "1"), ("B", "I"), ("C", "indeterminate"), ("D", "0")])
    assert labels == {"A": True, "D": False} and info["indeterminate"] == 2
    labels, info = collect_labels([("A", "I"), ("A", "1")])          # both indeterminate and positive
    assert "A" not in labels and info["conflicting"] == 1
    res, sample, d, path, key = build(tmp_path, pseudonymous=False)
    labs, _ = collect_labels([("MRN111", 1), ("MRN222", "I"), ("MRN333", 0), ("(no MRN) d1", 1)])
    prov = provenance(read_design(key), res, POL, labs, d["Design ID"])
    v = validate(res, labs, REVIEW_ID, design=DESIGN_ACCIO, provenance=prov, policy=POL)
    assert "MRN222" not in labs                                       # not counted as a negative
    assert not v.get("weighted")                                      # a sampled unit lacks a usable label


# --- privacy ------------------------------------------------------------------------------------------------
def test_reviewer_workbook_has_no_predictions_or_identifiers(tmp_path):
    _r, _s, _d, path, key = build(tmp_path)
    t = all_text(path)
    for leak in ("Likely", "Possible", "Score", "MRN111", "MRN222", "ACC-a1", "Crosswalk", "(no MRN)"):
        assert leak not in t, leak
    assert "Crosswalk" in load_workbook(key).sheetnames


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_pseudonymous_codes_translate_back_exactly(tmp_path):
    res, sample, d, path, key = build(tmp_path)
    pl = rows(path, "Patient labels")
    codes = [r["Review ID"] for r in pl]
    assert all(c.startswith("RV-") for c in codes) and len(set(codes)) == len(codes)
    design = read_design(key)
    truth = {"MRN111": 1, "MRN222": 0, "MRN333": 0, "(no MRN) d1": 1}
    from accio.research import norm_id
    labels, _ = collect_labels((c, truth[design["crosswalk"][norm_id(c)]]) for c in codes)
    # 1.8.7: translation only with the workbook's provenance (the unverified call is refused)
    from accio.research import MAPPING_DIGEST, KeyMismatchError, translate_verified
    with pytest.raises(KeyMismatchError):
        translate_labels(labels, design)
    about = {r[0]: r[1] for r in load_workbook(path)["About"].iter_rows(values_only=True)}
    wbinfo = {"Design ID": about["Design ID"], MAPPING_DIGEST: about[MAPPING_DIGEST], "ids": codes}
    internal = translate_verified(labels, design, wbinfo)
    assert set(internal) == {k for k in truth}
    prov = provenance(design, res, POL, internal, d["Design ID"])
    assert prov["verified"], prov["reasons"]
    v = validate(res, internal, REVIEW_ID, design=DESIGN_ACCIO, provenance=prov, policy=POL)
    assert v.get("weighted")
    # an unknown code is never matched to someone: since 1.8.6/1.8.7 it is refused outright
    with pytest.raises(KeyMismatchError):
        translate_verified({"RV-9999": True}, design, wbinfo)


# --- dates ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("dates,first,last,undated", [
    (["2025-12-01", "2025-02-01", "2024-11-30"], "2024-11-30", "2025-12-01", 0),          # ISO; lexical agrees
    (["31/12/2024", "13/02/2025"], "2024-12-31", "2025-02-13", 0),                          # day-first
    (["12/31/2024", "02/13/2025"], "2024-12-31", "2025-02-13", 0),                          # month-first
    (["03/04/2025", "2025-01-01"], "2025-01-01", "2025-01-01", 1),                          # ambiguous excluded
    (["not a date", "2025-13-45", "2025-05-05"], "2025-05-05", "2025-05-05", 2),            # invalid excluded
    ([], None, None, 2),                                                                    # missing
])
def test_first_last_dates_are_chronological(tmp_path, dates, first, last, undated):
    srcs = [f"x{i}" for i in range(max(len(dates), 2))]
    res = [R(s, "MRN9", "Unlikely", dates[i] if i < len(dates) else "") for i, s in enumerate(srcs)]
    _r, _s, _d, path, _k = build(tmp_path, picks=(srcs[0],), res=res)
    row = rows(path, "Patient labels")[0]
    assert row["First valid report date"] == first and row["Last valid report date"] == last
    assert row["Reports without a valid date"] == undated
    shown = [r["Report date (valid)"] for r in rows(path, "Reports")]
    valid = [s for s in shown if s]
    assert valid == sorted(valid) and shown[:len(valid)] == valid                # undated last, order agrees
    if valid:
        assert (valid[0][:10], valid[-1][:10]) == (first, last)


def test_dmy_ordering_beats_lexical(tmp_path):
    # lexically "13/02/2025" < "31/12/2024"; chronologically it is later
    res = [R("e1", "MRN5", "Unlikely", "13/02/2025"), R("e2", "MRN5", "Unlikely", "31/12/2024")]
    _r, _s, _d, path, _k = build(tmp_path, picks=("e1",), res=res)
    row = rows(path, "Patient labels")[0]
    assert (row["First valid report date"], row["Last valid report date"]) == ("2024-12-31", "2025-02-13")


# --- fail closed ----------------------------------------------------------------------------------------------
def _design(res, picks=("a1", "b1")):
    by = {r.source: r for r in res}
    sample = [by[s] for s in picks]
    per = {c: sum(r.classification == c for r in sample) for c in SCORE}
    return sample, sampling_design(res, sample, per, 1, "patient", POL)


def test_missing_design_results_or_policy_refused(tmp_path):
    res = cohort()
    sample, d = _design(res)
    with pytest.raises(ReviewExportError):
        export_review(sample, tmp_path / "a.xlsx")
    with pytest.raises(ReviewExportError, match="results"):
        export_review(sample, tmp_path / "a.xlsx", d, None, POL)
    with pytest.raises(ReviewExportError):
        export_review(sample, tmp_path / "a.xlsx", d, res, None)
    with pytest.raises(ReviewExportError):
        export_review(sample, tmp_path / "a.xlsx", d, res, "include_all")       # policy mismatch
    assert not (tmp_path / "a.xlsx").exists()


def test_cohort_mismatch_refused(tmp_path):
    res = cohort()
    sample, d = _design(res)
    with pytest.raises(ReviewExportError):
        export_review(sample, tmp_path / "b.xlsx", d, res[:-1], POL)            # different cohort
    stray = R("zz", "MRN999", "Likely", "2025-01-01")
    with pytest.raises(ReviewExportError):
        export_review(sample + [stray], tmp_path / "b.xlsx", d, res, POL)      # not in the cohort


def test_valid_export_and_report_level_still_supported(tmp_path):
    res = cohort()
    sample, d = _design(res)
    path, key = export_review(sample, tmp_path / "ok.xlsx", d, res, POL)
    assert len(rows(path, "Patient labels")) == 2 and len(rows(path, "Reports")) == 4
    by = {r.source: r for r in res}
    rs = [by["a1"], by["c2"]]
    dr = sampling_design(res, rs, {"Likely": 1, "Unlikely": 1}, 1, "report", POL)
    p2, k2 = export_review(rs, tmp_path / "rep.xlsx", dr)
    assert "Review" in load_workbook(p2).sheetnames
    assert REPORT_LABEL_COL in rows(p2, "Review")[0]


def test_annotation_column_still_refused():
    assert label_column_problem(ANNOTATION_COL)
    assert not label_column_problem(PATIENT_LABEL_COL)
