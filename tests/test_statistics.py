"""Phase 3: sampling unit, label handling, small-n warnings, patient-grouped cross-validation."""
from accio.engine import Profile, Result
from accio.research import grouped_cv, learn_weights, parse_label, review_sample, validate


def _r(mrn, cls, score, src):
    return Result(report_id=src, source=src, text="", score=score, classification=cls, requirement_met=True,
                  found=[], hits=[], meta={"MRN": mrn} if mrn else {})


def _cohort():
    out = []
    for i in range(40):                      # each patient: one Likely report and two Unlikely
        out += [_r(f"P{i}", "Likely", 9, f"a{i}"), _r(f"P{i}", "Unlikely", 0, f"b{i}"),
                _r(f"P{i}", "Unlikely", 0, f"c{i}")]
    out += [_r(f"Q{i}", "Unlikely", 0, f"q{i}") for i in range(60)]
    out += [_r("", "Possible", 3, f"x{i}") for i in range(3)]
    return out


def test_patient_sample_one_report_per_patient_at_patient_class():
    s = review_sample(_cohort(), {"Likely": 100, "Possible": 100, "Unlikely": 100})
    keys = [r.meta.get("MRN") or r.source for r in s]
    assert len(keys) == len(set(keys)) == 40 + 60 + 3
    assert all(r.classification == "Likely" for r in s if str(r.meta.get("MRN", "")).startswith("P"))


def test_report_sample_unit_still_available_and_reproducible():
    a = review_sample(_cohort(), {"Unlikely": 10}, unit="report")
    b = review_sample(_cohort(), {"Unlikely": 10}, unit="report")
    assert [r.source for r in a] == [r.source for r in b] and len(a) == 10


def test_indeterminate_labels_are_not_negative():
    for v in ("indeterminate", "excluded", "not reviewed", "?", ""):
        assert parse_label(v) is None


def test_small_n_warning_and_unit():
    res = _cohort()
    labels = {f"P{i}": True for i in range(5)} | {f"Q{i}": False for i in range(5)}
    v = validate(res, labels, "MRN")
    assert v["unit"].startswith("patients") and v["matched"] == 10
    assert any("fewer than" in w for w in v["warnings"])


def test_grouped_cv_keeps_patients_together_and_is_reported():
    prof = Profile.from_dict({"name": "t", "concepts": [{"name": "A", "weight": 3, "terms": ["a"]},
                                                       {"name": "B", "weight": 1, "terms": ["b"]}]})
    X = [[1.0, 0.0]] * 20 + [[0.0, 1.0]] * 20
    y = [1] * 20 + [0] * 20
    groups = [f"g{i // 2}" for i in range(40)]
    cv = grouped_cv(X, y, groups, prof)
    assert cv["folds"] == 5 and cv["n"] == 40
    assert cv["Sensitivity"] == 1.0 and cv["Specificity"] == 1.0
    assert "note" in grouped_cv(X[:2], y[:2], ["g", "g"], prof)


def test_learn_weights_reports_cross_validation():
    prof = Profile.from_dict({"name": "t", "likely_threshold": 3, "possible_threshold": 1,
                              "concepts": [{"name": "A", "weight": 3, "terms": ["alpha"]},
                                           {"name": "B", "weight": 1, "terms": ["beta"]}]})
    reps = [(f"r{i}", "alpha seen." if i % 2 else "beta seen.", {"MRN": f"M{i}"}) for i in range(30)]
    from accio.engine import analyze
    res = []
    for rid, text, meta in reps:
        r = analyze(text, prof)
        r.report_id = r.source = rid
        r.meta = meta
        res.append(r)
    labels = {f"M{i}": bool(i % 2) for i in range(30)}
    d, summary = learn_weights(res, labels, "MRN", prof)
    assert summary["cv"]["folds"] == 5 and "Cross-validated" in d["description"]
