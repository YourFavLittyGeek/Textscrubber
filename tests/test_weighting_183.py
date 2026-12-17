"""1.8.3: weights are computed in the unit that was sampled. Every expected number below is worked out by hand.

Fixture (16 reports):
  P1: Likely, Unlikely, Unlikely            -> patient class Likely
  P2: Possible, Unlikely                    -> Possible
  P3: Unlikely x4                           -> Unlikely
  P5: Unlikely + CONFIRMED duplicate (Likely)        -> Unlikely, or Likely when duplicates are included
  P6: Unlikely + SUSPECTED duplicate (Possible)      -> Possible, or Unlikely when suspected are excluded
  no MRN: n1 Likely, n2 Unlikely, n3 Unlikely        -> three independent patients
"""
import pytest

from accio.engine import Result
from accio.export import export_review, export_validation
from accio.research import (DESIGN_ACCIO, NONRESPONSE_ADJUSTED, REVIEW_ID, cohort_counts, provenance, read_design,
                            review_id, sampling_design, validate)

SCORE = {"Likely": 9, "Possible": 2, "Unlikely": 0}


def R(src, mrn, cls, **meta):
    m = {k.replace("_", " "): v for k, v in meta.items()}
    if mrn:
        m["MRN"] = mrn
    return Result(report_id=src, source=src, text=f"report {src}", score=SCORE[cls], classification=cls,
                  requirement_met=True, found={}, hits=[], meta=m)


def cohort():
    return [R("p1a", "P1", "Likely"), R("p1b", "P1", "Unlikely"), R("p1c", "P1", "Unlikely"),
            R("p2a", "P2", "Possible"), R("p2b", "P2", "Unlikely"),
            R("p3a", "P3", "Unlikely"), R("p3b", "P3", "Unlikely"), R("p3c", "P3", "Unlikely"),
            R("p3d", "P3", "Unlikely"),
            R("p5a", "P5", "Unlikely"), R("p5b", "P5", "Likely", Duplicate="Exact duplicate: p5a"),
            R("p6a", "P6", "Unlikely"), R("p6b", "P6", "Possible", Duplicate_check="Same text, other date: p6a"),
            R("n1", "", "Likely"), R("n2", "", "Unlikely"), R("n3", "", "Unlikely")]


# (patient units by class, report units by class) per policy, counted by hand from the fixture
EXPECTED_COUNTS = {
    "exclude_confirmed": ({"Likely": 2, "Possible": 2, "Unlikely": 4}, {"Likely": 2, "Possible": 2, "Unlikely": 11}),
    "exclude_confirmed_and_suspected": ({"Likely": 2, "Possible": 1, "Unlikely": 5},
                                        {"Likely": 2, "Possible": 1, "Unlikely": 11}),
    "include_all": ({"Likely": 3, "Possible": 2, "Unlikely": 3}, {"Likely": 3, "Possible": 2, "Unlikely": 11}),
}


@pytest.mark.parametrize("policy", list(EXPECTED_COUNTS))
def test_cohort_counts_by_unit_and_policy(policy):
    pat, rep = EXPECTED_COUNTS[policy]
    res = cohort()
    assert cohort_counts(res, "patient", policy) == pat          # 8 patient units, never 14-16 reports
    assert sum(pat.values()) == 8                                # P1 P2 P3 P5 P6 + 3 no-MRN, each once
    assert cohort_counts(res, "report", policy) == rep
    # the recorded design strata equal the independent counts
    for unit, exp in (("patient", pat), ("report", rep)):
        d = sampling_design(res, [], {}, 1, unit, policy)
        assert {r["Stratum (Accio class)"]: r["Eligible"] for r in d["strata"]} == exp


def test_review_id_column_never_implies_a_unit():
    with pytest.raises(ValueError):
        cohort_counts(cohort(), REVIEW_ID)


def _run(tmp_path, unit, picks, truth, drop=(), weighting=None, policy="exclude_confirmed"):
    """Sample = the given sources (the representative report for patient units), export the review and key
    files, label them, verify, validate - the same path the app uses."""
    res = cohort()
    by_src = {r.source: r for r in res}
    sample = [by_src[s] for s in picks]
    per = {c: sum(r.classification == c for r in sample) for c in SCORE}
    d = sampling_design(res, sample, per, 1, unit, policy)
    path, key = export_review(sample, tmp_path / f"{unit}.xlsx", d, res, policy, pseudonymous=False)
    labels = {review_id(by_src[s], unit): truth[s] for s in picks if s not in drop}
    prov = provenance(read_design(key), res, policy, labels, d["Design ID"])
    assert prov["verified"], prov["reasons"]
    kw = {"weighting": weighting} if weighting else {}
    return validate(res, labels, REVIEW_ID, policy, DESIGN_ACCIO, prov, **kw)


# patient units: Likely P1 (true) and n1 (false); Possible P2 (true) and P6 (false); Unlikely P3 (true), n2 (false)
P_PICKS = ["p1a", "n1", "p2a", "p6b", "p3a", "n2"]
P_TRUTH = {"p1a": True, "n1": False, "p2a": True, "p6b": False, "p3a": True, "n2": False}


def test_patient_level_weights_hand_calculated(tmp_path):
    v = _run(tmp_path, "patient", P_PICKS, P_TRUTH)
    assert v["weighted"] and v["weight unit"] == "patient"
    assert v["cohort"] == {"Likely": 2, "Possible": 2, "Unlikely": 4}
    assert v["sampled"] == v["labelled"] == {"Likely": 2, "Possible": 2, "Unlikely": 2}
    assert v["weights"] == {"Likely": 1.0, "Possible": 1.0, "Unlikely": 2.0}       # 2/2, 2/2, 4/2
    s, l_ = v["strict_w"], v["lenient_w"]
    # strict (Likely = positive): TP P1 1; FP n1 1; FN P2 1 + P3 2 = 3; TN P6 1 + n2 2 = 3
    assert (s["TP"], s["FP"], s["FN"], s["TN"], s["N"]) == (1, 1, 3, 3, 8)
    assert s["Sensitivity"][0] == pytest.approx(1 / 4) and s["Specificity"][0] == pytest.approx(3 / 4)
    assert s["PPV"][0] == pytest.approx(1 / 2)
    # lenient (Likely or Possible): TP P1 + P2 = 2; FP n1 + P6 = 2; FN P3 2; TN n2 2
    assert (l_["TP"], l_["FP"], l_["FN"], l_["TN"]) == (2, 2, 2, 2)
    assert l_["Sensitivity"][0] == pytest.approx(0.5)
    assert v["eligible patient units"] == 8 and v["eligible reports"] == 15


def test_report_level_weights_hand_calculated(tmp_path):
    picks = ["p1a", "n1", "p2a", "p6b", "p3a", "n2"]
    v = _run(tmp_path, "report", picks, P_TRUTH)
    assert v["weight unit"] == "report"
    assert v["cohort"] == {"Likely": 2, "Possible": 2, "Unlikely": 11}
    assert v["weights"] == {"Likely": 1.0, "Possible": 1.0, "Unlikely": 5.5}       # 11/2
    s = v["strict_w"]
    # TP 1; FP 1; FN 1 + 5.5; TN 1 + 5.5; N = 15 eligible reports
    assert (s["TP"], s["FP"], s["FN"], s["TN"], s["N"]) == (1, 1, 6.5, 6.5, 15)
    assert s["Sensitivity"][0] == pytest.approx(1 / 7.5)


def test_fails_under_1_8_2_report_denominator(tmp_path):
    """1.8.2 counted REPORTS (Unlikely 11) for a PATIENT sample: weight 5.5 and N 15 instead of 2 and 8."""
    v = _run(tmp_path, "patient", P_PICKS, P_TRUTH)
    assert v["weights"]["Unlikely"] == 2.0 and v["strict_w"]["N"] == 8


@pytest.mark.parametrize("policy, weights", [
    ("exclude_confirmed_and_suspected", {"Likely": 1.0, "Possible": 1.0, "Unlikely": 2.5}),   # 2/2, 1/1, 5/2
    ("include_all", {"Likely": 1.5, "Possible": 1.0, "Unlikely": 1.5}),                       # 3/2, 2/2, 3/2
])
def test_patient_weights_under_other_policies(tmp_path, policy, weights):
    # same units where eligible; P6 is Unlikely when suspected duplicates are excluded
    picks = {"exclude_confirmed_and_suspected": ["p1a", "n1", "p2a", "p3a", "n2"],
             "include_all": ["p1a", "n1", "p2a", "p6b", "p3a", "n2"]}[policy]
    v = _run(tmp_path, "patient", picks, P_TRUTH, policy=policy)
    assert v["weights"] == weights
    assert v["strict_w"]["N"] == pytest.approx(8)


def test_missing_label_withholds_design_weights(tmp_path):
    v = _run(tmp_path, "patient", P_PICKS, P_TRUTH, drop=("p3a",))
    assert not v["weighted"] and "strict_w" not in v
    assert v["missing"] == {"Likely": 0, "Possible": 0, "Unlikely": 1}
    assert "1 of 2 sampled Unlikely" in v["weighted_note"]
    assert v["strict"]["N"] == 5                                   # unweighted results still given


def test_nonresponse_adjusted_is_explicit_with_bounds(tmp_path):
    v = _run(tmp_path, "patient", P_PICKS, P_TRUTH, drop=("p3a",), weighting=NONRESPONSE_ADJUSTED)
    assert v["weighted"] and v["method"] == NONRESPONSE_ADJUSTED and "missing at random" in v["assumption"]
    assert v["weights"]["Unlikely"] == 4.0                          # 4 eligible / 1 labelled
    s = v["strict_w"]
    assert (s["TP"], s["FP"], s["FN"], s["TN"]) == (1, 1, 1, 5)     # TN: P6 1 + n2 4
    # bounds at design weight 2 for the missing P3: negative -> sens 1/2; positive -> FN 1 + 2 -> sens 1/4
    assert v["bounds missing all negative"]["strict"]["Sensitivity"] == pytest.approx(1 / 2)
    assert v["bounds missing all positive"]["strict"]["Sensitivity"] == pytest.approx(1 / 4)


def test_unit_mismatch_never_weighted(tmp_path):
    res = cohort()
    by_src = {r.source: r for r in res}
    sample = [by_src[s] for s in P_PICKS]
    d = sampling_design(res, sample, {"Likely": 2, "Possible": 2, "Unlikely": 2}, 1, "patient")
    _p, key = export_review(sample, tmp_path / "x.xlsx", d, res, "exclude_confirmed", pseudonymous=False)
    labels = {review_id(by_src[s], "patient"): P_TRUTH[s] for s in P_PICKS}
    prov = provenance(read_design(key), res, "exclude_confirmed", labels, d["Design ID"])
    # the same verified patient design forced to report level: recorded counts no longer match
    forced = dict(prov, unit="report")
    v = validate(res, labels, REVIEW_ID, "exclude_confirmed", DESIGN_ACCIO, forced)
    assert not v["weighted"] and "differ" in v["weighted_note"]
    # labels matched by Accession (report level) against a patient design
    v2 = validate(res, {"X": True}, "Accession", "exclude_confirmed", DESIGN_ACCIO, prov)
    assert not v2["weighted"] and "sample was drawn by patient" in v2["weighted_note"]
    # a key file without the unit or strata
    v3 = validate(res, labels, REVIEW_ID, "exclude_confirmed", DESIGN_ACCIO, {"verified": True})
    assert not v3["weighted"]


def test_validation_workbook_reports_units(tmp_path):
    from openpyxl import load_workbook

    from accio.engine import Profile
    v = _run(tmp_path, "patient", P_PICKS, P_TRUTH, drop=("p3a",))
    prof = Profile.from_dict({"name": "t", "concepts": [{"name": "A", "weight": 1, "terms": ["a"]}]})
    export_validation(v, prof, tmp_path / "val.xlsx")
    rows = {r[0]: r[1:] for r in load_workbook(tmp_path / "val.xlsx")["Validation"].iter_rows(values_only=True)
            if r and r[0]}
    assert rows["Weighting performed"][0] == "no"
    assert rows["Eligible reports"][0] == 15 and rows["Eligible patient units"][0] == 8
    assert rows["Unlikely"][:4] == (4, 2, 1, 1)       # eligible, sampled, labelled, missing
    assert "a report without MRN is its own patient" in rows["Unit of analysis"][0]
