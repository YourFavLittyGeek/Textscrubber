"""1.8.7: second-reviewer comparison over verified review units. Every expected value is hand-calculated in
the comments (synthetic data only; these check the software, not any clinical claim)."""
import math
import shutil

import pytest
from openpyxl import load_workbook

from accio.export import export_adjudication
from accio.research import (DESIGN_ACCIO, REVIEW_ID, collect_label_states, kappa, rater_agreement, read_design)
from test_integrity_186 import _app, _gui, cohort, export

NAN = float("nan")


def st(d):
    """{'u1': 'P'|'N'|'I'|'?'|''} -> label states (as read from a workbook)."""
    m = {"P": "1", "N": "0", "I": "I", "?": "maybe", "": ""}
    return collect_label_states((k, m[v]) for k, v in d.items())


def pairs(*spec):
    """spec: (r1, r2, count) ... -> (states1, states2, units)."""
    a, b, units, i = {}, {}, [], 0
    for x, y, n in spec:
        for _ in range(n):
            i += 1
            u = f"U{i:03d}"
            a[u], b[u] = x, y
            units.append(u)
    return st(a), st(b), units


def close(x, y, tol=1e-9):
    return (x != x and y != y) or abs(x - y) <= tol


def test_perfect_agreement():
    # 4 PP, 6 NN: po = 1; pe = .4*.4 + .6*.6 = .52; kappa = (1-.52)/(1-.52) = 1
    ag = rater_agreement(*pairs(("P", "P", 4), ("N", "N", 6)))
    assert ag["binary kappa"][0] == 1 and ag["binary raw agreement"][0] == 1
    assert ag["positive agreement"] == 1 and ag["negative agreement"] == 1 and ag["disagreements"] == []


def test_complete_disagreement():
    # PN x2, NP x2: po = 0; pe = .5*.5 + .5*.5 = .5; kappa = (0-.5)/.5 = -1; PA = 0/(0+4) = 0; NA = 0
    ag = rater_agreement(*pairs(("P", "N", 2), ("N", "P", 2)))
    assert close(ag["binary kappa"][0], -1) and ag["positive agreement"] == 0 and ag["negative agreement"] == 0
    assert ag["Positive-negative disagreements"] == 4 and len(ag["disagreements"]) == 4


def test_partial_agreement_textbook():
    # a=20 (PP), b=5 (PN), c=10 (NP), d=15 (NN), n=50
    # po = 35/50 = .7; p1+ = 25/50 = .5; p2+ = 30/50 = .6; pe = .5*.6 + .5*.4 = .5; kappa = (.7-.5)/.5 = .4
    # PA = 2*20/(40+15) = .727273; NA = 2*15/(30+15) = .666667; PI = |20-15|/50 = .1; BI = |5-10|/50 = .1
    # Wilson 95 % for 35/50: centre .685730, half-width .123234 -> (.56250, .80896)
    ag = rater_agreement(*pairs(("P", "P", 20), ("P", "N", 5), ("N", "P", 10), ("N", "N", 15)))
    assert close(ag["binary kappa"][0], 0.4) and close(ag["binary raw agreement"][0], 0.7)
    assert close(ag["positive agreement"], 40 / 55) and close(ag["negative agreement"], 30 / 45)
    assert close(ag["prevalence index"], 0.1) and close(ag["bias index"], 0.1)
    lo, hi = ag["binary raw agreement"][1:]
    assert abs(lo - 0.56250) < 5e-4 and abs(hi - 0.80896) < 5e-4
    k, klo, khi = ag["binary kappa"]
    assert klo < k < khi                                            # bootstrap interval around the estimate
    assert rater_agreement(*pairs(("P", "P", 20), ("P", "N", 5), ("N", "P", 10), ("N", "N", 15)))["binary kappa"] \
        == ag["binary kappa"]                                       # fixed seed: reproducible
    # cross-check against the independent binary kappa() used since 1.6
    r1 = [True] * 25 + [False] * 25
    r2 = [True] * 20 + [False] * 5 + [True] * 10 + [False] * 15
    assert close(kappa(r1, r2), 0.4)


def test_three_category():
    # PP3 NN3 II1 PI1 NI1 IP1 (n=10): po = 7/10
    # R1 marginals P4 N4 I2 (.4 .4 .2); R2 P4 N3 I3 (.4 .3 .3); pe = .16 + .12 + .06 = .34
    # kappa3 = (.7 - .34)/(1 - .34) = .545454...
    # binary: only PP3, NN3 -> n=6, kappa 1; excluded for indeterminate: 4
    ag = rater_agreement(*pairs(("P", "P", 3), ("N", "N", 3), ("I", "I", 1), ("P", "I", 1), ("N", "I", 1),
                                ("I", "P", 1)))
    assert ag["3-category n"] == 10 and close(ag["3-category raw agreement"][0], 0.7)
    assert close(ag["3-category kappa"][0], 0.36 / 0.66)
    assert ag["binary n (both positive or negative)"] == 6 and ag["binary kappa"][0] == 1
    assert ag["excluded from binary kappa"] == {"indeterminate (either reviewer)": 4,
                                                 "missing or invalid (either reviewer)": 0}
    assert ag["Positive-indeterminate disagreements"] == 2 and ag["Negative-indeterminate disagreements"] == 1
    assert ag["Indeterminate-indeterminate"] == 1 and ag["table"]["Indeterminate"]["Positive"] == 1


def test_missing_is_never_negative():
    # u1 P/P, u2 N/-, u3 -/N, u4 I/P, u5 P/P: answered by both = u1,u4,u5 (3); missing R1 1, R2 1
    # binary: u1, u5 both P -> kappa undefined (pe = 1), raw agreement 1
    s1, s2 = st({"u1": "P", "u2": "N", "u3": "", "u4": "I", "u5": "P"}), \
        st({"u1": "P", "u2": "", "u3": "N", "u4": "P", "u5": "P"})
    ag = rater_agreement(s1, s2, ["u1", "u2", "u3", "u4", "u5"])
    assert ag["3-category n"] == 3 and ag["Missing labels (reviewer 1)"] == 1 and ag["Missing labels (reviewer 2)"] == 1
    assert ag["table"]["Negative"]["Missing"] == 1 and ag["table"]["Missing"]["Negative"] == 1
    assert ag["Negative-negative"] == 0                              # a missing answer did not become negative
    assert ag["Unmatched review units (not answered by both)"] == 2
    assert ag["binary kappa"][0] != ag["binary kappa"][0] and ag["binary raw agreement"][0] == 1
    assert any("undefined" in n for n in ag["notes"])
    assert sorted(ag["disagreements"]) == ["U2", "U3", "U4"]


def test_invalid_answers_are_their_own_state():
    ag = rater_agreement(st({"u1": "?", "u2": "P"}), st({"u1": "P", "u2": "P"}), ["u1", "u2"])
    assert ag["Invalid labels (reviewer 1)"] == 1 and ag["table"]["Invalid"]["Positive"] == 1
    assert ag["3-category n"] == 1


@pytest.mark.parametrize("cat", ["P", "N"])
def test_single_category_kappa_undefined(cat):
    ag = rater_agreement(*pairs((cat, cat, 5)))
    assert ag["binary kappa"][0] != ag["binary kappa"][0] and ag["binary raw agreement"][0] == 1
    assert (ag["positive agreement"] == 1) if cat == "P" else (ag["negative agreement"] == 1)
    assert math.isnan(ag["negative agreement"] if cat == "P" else ag["positive agreement"])


def test_imbalanced_categories_flagged():
    # a=1 b=2 c=2 d=45: po = 46/50 = .92; p+ = .06 both; pe = .0036 + .8836 = .8872
    # kappa = (.92 - .8872)/(.1128) = .290780; PI = 44/50 = .88 > .5 -> paradox note; PA = 2/6; NA = 90/94
    ag = rater_agreement(*pairs(("P", "P", 1), ("P", "N", 2), ("N", "P", 2), ("N", "N", 45)))
    assert close(ag["binary kappa"][0], 0.0328 / 0.1128) and close(ag["prevalence index"], 0.88)
    assert close(ag["positive agreement"], 1 / 3) and close(ag["negative agreement"], 90 / 94)
    assert any("Prevalence index" in n for n in ag["notes"])


def test_zero_denominators():
    ag = rater_agreement(st({}), st({}), ["u1", "u2"])
    assert ag["3-category n"] == 0 and math.isnan(ag["3-category kappa"][0]) and math.isnan(ag["positive agreement"])
    assert any("cannot be calculated" in n for n in ag["notes"])


def test_duplicate_units_refused():
    with pytest.raises(ValueError):
        rater_agreement(st({}), st({}), ["u1", "U1"])


# ---- through the GUI: verified second reviewer --------------------------------------------------------------
def _fill(src, dst, answers, notes=None, reverse=False):
    """A reviewer's copy of the workbook: answers {internal id: 'P'|'N'|'I'|''} via the key's codes."""
    shutil.copy(src, dst)
    wb = load_workbook(dst)
    ws = wb["Patient labels"]
    h = [c.value for c in ws[1]]
    li, ii, ni = h.index(next(x for x in h if str(x).startswith("Patient-level"))), h.index("Review ID"), \
        h.index("Reviewer notes")
    m = {"P": 1, "N": 0, "I": "I", "": None}
    for row in ws.iter_rows(min_row=2):
        code = row[ii].value
        row[li].value = m[answers.get(code, "")]
        row[ni].value = (notes or {}).get(code)
    if reverse:                                                     # reorder rows: must not matter
        vals = [[c.value for c in r] for r in ws.iter_rows(min_row=2)]
        for r, v in zip(ws.iter_rows(min_row=2), reversed(vals)):
            for c, x in zip(r, v):
                c.value = x
    wb.save(dst)
    return dst


def _read(path):
    from accio.research import norm_id
    wb = load_workbook(path)
    rows = list(wb["Patient labels"].iter_rows(values_only=True))
    h = list(rows[0])
    ii, li, ni = h.index("Review ID"), h.index(next(x for x in h if str(x).startswith("Patient-level"))), \
        h.index("Reviewer notes")
    states = collect_label_states((r[ii], r[li]) for r in rows[1:])
    from accio.research import read_review_workbook          # 1.8.8: identity incl. per-row check codes
    info = {**read_review_workbook(path, "Patient labels"),
            "notes": {norm_id(r[ii]): r[ni] for r in rows[1:] if r[ni]}}
    return states, info


def _load_both(tmp_path, monkeypatch, a1, a2, other_design=False, reverse=False):
    res = cohort()
    from accio.export import reviewer_paths                  # 1.8.8 F2: each reviewer labels their own copy
    s, d, w, k = export(tmp_path, res, ["a1", "b1", "c1", "e1", "n1"], "R.xlsx", reviewers=["R1", "R2"])
    w2 = reviewer_paths(tmp_path / "R.xlsx", ["R1", "R2"])[1]
    codes = sorted(read_design(k)["crosswalk"])
    msgs = []
    app = _app(monkeypatch, res, msgs)
    g = _gui()
    monkeypatch.setattr(g.filedialog, "askopenfilename", lambda **kw: str(k))
    f1 = _fill(w, tmp_path / "r1.xlsx", {c.upper(): x for c, x in zip(codes, a1)}, notes={codes[0].upper(): "see 2nd"})
    s1, i1 = _read(f1)
    app._labels_loaded(s1["labels"], REVIEW_ID, 0, DESIGN_ACCIO, i1["Design ID"], workbook=i1, states=s1)
    assert [m[0] for m in msgs if m[0] == "showerror"] == []
    src2 = w2
    if other_design:
        _s2, _d2, src2, _k2 = export(tmp_path, res, ["a1", "b1", "c1", "e1", "n1"], "OTHER.xlsx")
    f2 = _fill(src2, tmp_path / "r2.xlsx", {c.upper(): x for c, x in zip(codes, a2)}, reverse=reverse)
    s2, i2 = _read(f2)
    app._rater2_loaded(s2["labels"], REVIEW_ID, 0, DESIGN_ACCIO, i2["Design ID"], workbook=i2, states=s2)
    return app, msgs, k


def test_gui_second_reviewer_verified_and_counted(tmp_path, monkeypatch):
    # 5 units: P/P, N/N, I/P, P/N, ''/N -> both answered 4; PP1 NN1 PN1 IP1; missing R1 1
    app, msgs, k = _load_both(tmp_path, monkeypatch, ["P", "N", "I", "P", ""], ["P", "N", "P", "N", "N"],
                              reverse=True)
    ag = app.val["inter_rater"]
    assert [m[0] for m in msgs if m[0] == "showerror"] == []
    assert ag["units"] == 5 and ag["3-category n"] == 4 and ag["Positive-positive"] == 1 and ag["Negative-negative"] == 1
    assert ag["Positive-negative disagreements"] == 1 and ag["Positive-indeterminate disagreements"] == 1
    assert ag["Missing labels (reviewer 1)"] == 1 and len(ag["disagreements"]) == 3
    assert "Accio (Likely) vs Reviewer 1" in ag["accio"]
    # adjudication workbook: review codes only, nothing resolved
    out = tmp_path / "adj.xlsx"
    monkeypatch.setattr(_gui().filedialog, "asksaveasfilename", lambda **kw: str(out))
    app.save_adjudication()
    rows = list(load_workbook(out)["Adjudication"].iter_rows(values_only=True))
    assert len(rows) == 4 and all(str(r[0]).startswith("RV-") for r in rows[1:])
    h = list(rows[0])                                       # 1.8.8: columns found by name (row check column added)
    st_i, fin_i = h.index("Adjudication status"), h.index("Final adjudicated label (1 / 0 / I)")
    assert {r[st_i] for r in rows[1:]} == {"pending"} and {r[fin_i] for r in rows[1:]} == {None}
    text = " ".join(str(c) for ws in load_workbook(out).worksheets for r in ws.iter_rows(values_only=True)
                    for c in r if c is not None)
    for leak in ("M111", "M222", "M333", "M444", "(no MRN)", "Likely", "Crosswalk"):
        assert leak not in text


def test_gui_second_reviewer_from_other_design_refused(tmp_path, monkeypatch):
    app, msgs, _k = _load_both(tmp_path, monkeypatch, ["P"] * 5, ["P"] * 5, other_design=True)
    assert msgs[-1][0] == "showerror" and "NOT compared" in msgs[-1][1]
    assert "inter_rater" not in app.val


def test_gui_second_reviewer_edited_ids_refused(tmp_path, monkeypatch):
    res = cohort()
    from accio.export import reviewer_paths
    s, d, w, k = export(tmp_path, res, ["a1", "b1"], "R.xlsx", reviewers=["R1", "R2"])
    w2 = reviewer_paths(tmp_path / "R.xlsx", ["R1", "R2"])[1]
    msgs = []
    app = _app(monkeypatch, res, msgs)
    monkeypatch.setattr(_gui().filedialog, "askopenfilename", lambda **kw: str(k))
    s1, i1 = _read(_fill(w, tmp_path / "r1.xlsx", {"RV-0001": "P", "RV-0002": "N"}))
    app._labels_loaded(s1["labels"], REVIEW_ID, 0, DESIGN_ACCIO, i1["Design ID"], workbook=i1, states=s1)
    s2, i2 = _read(_fill(w2, tmp_path / "r2.xlsx", {"RV-0001": "P", "RV-0002": "N"}))
    for bad in ({**i2, "ids": ["RV-0001", "RV-0001"]}, {**i2, "ids": ["RV-0001", "RV-0009"]}):
        msgs.clear()
        app._rater2_loaded(s2["labels"], REVIEW_ID, 0, DESIGN_ACCIO, i2["Design ID"], workbook=bad, states=s2)
        assert msgs[-1][0] == "showerror" and "inter_rater" not in app.val


def test_gui_coded_and_legacy_never_mixed(tmp_path, monkeypatch):
    res = cohort()
    s, d, w, k = export(tmp_path, res, ["a1", "b1"], "R.xlsx")
    msgs = []
    app = _app(monkeypatch, res, msgs)
    monkeypatch.setattr(_gui().filedialog, "askopenfilename", lambda **kw: str(k))
    s1, i1 = _read(_fill(w, tmp_path / "r1.xlsx", {"RV-0001": "P", "RV-0002": "N"}))
    app._labels_loaded(s1["labels"], REVIEW_ID, 0, DESIGN_ACCIO, i1["Design ID"], workbook=i1, states=s1)
    legacy = collect_label_states([("M111", "1"), ("M222", "0")])
    app._rater2_loaded(legacy["labels"], REVIEW_ID, 0, "Unknown", "", workbook={"ids": ["M111", "M222"]},
                       states=legacy)
    assert msgs[-1][0] == "showerror" and "inter_rater" not in app.val


def test_adjudication_never_overwrites():
    import tempfile
    from pathlib import Path
    p = Path(tempfile.mkdtemp()) / "a.xlsx"
    p.write_bytes(b"x")
    from accio.export import ReviewExportError
    with pytest.raises(ReviewExportError):
        export_adjudication(rater_agreement(st({}), st({}), []), p, str)
    assert p.read_bytes() == b"x"
