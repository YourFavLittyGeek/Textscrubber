"""1.8.7 M3: positive, negative, indeterminate, missing and invalid answers are counted separately everywhere
(validation results, weighting notes, validation workbook, GUI). The 1.8.3 weighting rule is unchanged."""
from openpyxl import load_workbook

from accio.export import export_validation
from accio.research import (DESIGN_ACCIO, REVIEW_ID, collect_label_states, provenance, read_design,
                            translate_states, validate)
from test_integrity_186 import _app, _gui, cohort, code_of, export, wb_info

POL = "exclude_confirmed"
PICKS = ["a1", "b1", "c1", "e1", "n1", "n2"]
#        M111 Likely, M222 Possible, M333 Unlikely, M444 Likely, (no MRN) n1 Likely, n2 Unlikely


def _load(tmp_path, answers):
    res = cohort()
    s, d, w, k = export(tmp_path, res, PICKS, "R.xlsx")
    code = code_of(k)
    states = collect_label_states((code[m], a) for m, a in answers.items())
    tr = translate_states(states, read_design(k), wb_info(w))
    prov = provenance(read_design(k), res, POL, tr["labels"], d["Design ID"], tr)
    return res, tr, prov, validate(res, tr["labels"], REVIEW_ID, POL, DESIGN_ACCIO, prov, states=tr)


MIXED = {"M111": "1", "M222": "I", "M333": "", "M444": "maybe", "(no MRN) n1": "0", "(no MRN) n2": "0"}


def test_states_are_distinct():
    st = collect_label_states([("a", "1"), ("b", "0"), ("c", "I"), ("d", "maybe"), ("e", ""), ("f", "1"), ("f", "0")])
    assert st["labels"] == {"A": True, "B": False} and st["indeterminate"] == {"C"}
    assert st["unrecognised"] == {"D"} and st["conflicting"] == {"F"} and "E" not in str(st)


def test_counts_and_breakdown_hand_calculated(tmp_path):
    # 6 sampled: P1 (M111), N2 (n1, n2), I1 (M222), invalid 1 (M444), missing 1 (M333)
    res, tr, prov, v = _load(tmp_path, MIXED)
    assert v["label counts"] == {"Positive": 1, "Negative": 2, "Indeterminate": 1,
                                 "Invalid (conflicting or unrecognised)": 1, "Missing (sampled, no answer)": 1}
    i = prov["info"]
    assert (i["Sampled cases without a label"], i["Sampled units labelled indeterminate"],
            i["Sampled units with an invalid answer"], i["Sampled units with no answer (missing)"]) == (3, 1, 1, 1)
    assert not v["weighted"]
    # the only Possible patient (M222) is indeterminate -> named as the reason
    assert "no labelled Possible cases (1 sampled Possible patients were labelled indeterminate)" in v["weighted_note"]
    w = next(x for x in v["warnings"] if "positive/negative label" in x)
    assert "1 indeterminate, 1 missing (no answer), 1 invalid" in w


def test_indeterminate_never_negative(tmp_path):
    # with M222 indeterminate the confusion matrix has 3 labelled units, none of them M222
    _r, _tr, _p, v = _load(tmp_path, MIXED)
    assert v["matched"] == 3 and v["strict"]["N"] == 3


def test_per_stratum_note_when_other_strata_labelled(tmp_path):
    # Possible labelled (M222 = 0), Unlikely M333 indeterminate: note says 1 of 2 Unlikely (1 indeterminate)
    ans = {"M111": "1", "M222": "0", "M333": "I", "M444": "1", "(no MRN) n1": "0", "(no MRN) n2": "0"}
    _r, _tr, _p, v = _load(tmp_path, ans)
    assert "1 of 2 sampled Unlikely (1 indeterminate, 0 missing or invalid)" in v["weighted_note"]
    assert v["indeterminate"] == {"Likely": 0, "Possible": 0, "Unlikely": 1}


def test_weighting_rule_unchanged_when_complete(tmp_path):
    ans = {"M111": "1", "M222": "0", "M333": "0", "M444": "1", "(no MRN) n1": "0", "(no MRN) n2": "0"}
    res, tr, prov, v = _load(tmp_path, ans)
    v_old = validate(res, tr["labels"], REVIEW_ID, POL, DESIGN_ACCIO, prov)     # 1.8.6 call, no states
    assert v["weighted"] and v_old["weighted"]
    for k in ("strict_w", "lenient_w", "weights"):
        assert v[k] == v_old[k]


def test_validation_workbook_shows_states(tmp_path):
    _r, _tr, _p, v = _load(tmp_path, MIXED)

    class P:
        name = "test"
    out = export_validation(v, P(), tmp_path / "val.xlsx")
    rows = {r[0]: r[1] for r in load_workbook(out)["Validation"].iter_rows(values_only=True) if r and r[0]}
    assert rows["Indeterminate"] == 1 and rows["Missing (sampled, no answer)"] == 1
    assert rows["Invalid (conflicting or unrecognised)"] == 1 and rows["Sampled units labelled indeterminate"] == 1


def test_no_design_missing_not_known():
    res = cohort()
    st = collect_label_states([("M111", "1"), ("M222", "I")])
    v = validate(res, st["labels"], "MRN", POL, "Unknown", None, states=st)
    assert v["label counts"]["Indeterminate"] == 1
    assert v["label counts"]["Missing (sampled, no answer)"] == "not known (no design)"


def test_gui_shows_separate_counts(tmp_path, monkeypatch):
    res = cohort()
    s, d, w, k = export(tmp_path, res, PICKS, "R.xlsx")
    code = code_of(k)
    msgs = []
    app = _app(monkeypatch, res, msgs)
    monkeypatch.setattr(_gui().filedialog, "askopenfilename", lambda **kw: str(k))
    states = collect_label_states((code[m], a) for m, a in MIXED.items())
    app._labels_loaded(states["labels"], REVIEW_ID, 1, DESIGN_ACCIO, d["Design ID"], workbook=wb_info(w),
                       states=states)
    t = app._label_counts_text()
    assert "1 positive" in t and "2 negative" in t and "1 indeterminate" in t and "1 invalid" in t and "1 missing" in t
