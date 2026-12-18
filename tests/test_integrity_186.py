"""1.8.6 corrective tests (synthetic data only; engineering checks, not clinical validation).
H1  a key file is used only with the reviewer workbook it was exported with (mapping digest), else nothing changes.
M1  the GUI shows export refusals and claims no success.
M2  export_review accepts only the exact sample of the design, each unit once, and never changes the design."""
import copy
import random

import pytest
from openpyxl import load_workbook

from accio.engine import Result
from accio.export import ReviewExportError, export_review
from accio.research import (DESIGN_ACCIO, MAPPING_DIGEST, REVIEW_ID, KeyMismatchError, provenance, read_design,
                            sampling_design, translate_verified, validate)

SCORE = {"Likely": 9, "Possible": 2, "Unlikely": 0}
POL = "exclude_confirmed"


def R(src, mrn, cls, date="", **meta):
    m = {k.replace("_", " "): v for k, v in meta.items()}
    if mrn:
        m["MRN"] = mrn
    if date:
        m["Report date"] = date
    return Result(report_id=src, source=src, text=f"text of {src}", score=SCORE[cls], classification=cls,
                  requirement_met=True, found={}, hits=[], meta=m)


def cohort(extra=()):
    return [R("a1", "M111", "Likely", "2025-06-01"), R("a2", "M111", "Unlikely", "2025-01-01"),
            R("a3", "M111", "Unlikely", "2025-09-01"),
            R("b1", "M222", "Possible", "2025-02-01"), R("c1", "M333", "Unlikely", "2025-03-03"),
            R("e1", "M444", "Likely", "2025-04-04"), R("n1", "", "Likely"), R("n2", "", "Unlikely"),
            R("x1", "M555", "Likely", "2025-05-05", Duplicate="Exact duplicate: a1"), *extra]


def design_for(res, picks, unit="patient", policy=POL):
    by = {r.source: r for r in res}
    s = [by[p] for p in picks]
    per = {c: sum(r.classification == c for r in s) for c in SCORE}
    return s, sampling_design(res, s, per, 1, unit, policy)


def export(tmp_path, res, picks, name, **kw):
    s, d = design_for(res, picks)
    w, k = export_review(s, tmp_path / name, d, res, POL, **kw)
    return s, d, w, k


def wb_info(path, sheet="Patient labels"):
    # 1.8.8: the production reader (Design ID, digest, row-integrity version, (Review ID, row check) per row)
    from accio.research import read_review_workbook
    return read_review_workbook(path, sheet)


def code_of(key_path):
    d = read_design(key_path)
    return {v: k for k, v in d["crosswalk"].items()}          # internal id -> code


# ============================ H1 ============================================================================
def test_h1_correct_pair_translates_exactly(tmp_path):
    res = cohort()
    s, d, w, k = export(tmp_path, res, ["a1", "b1", "c1", "n1"], "A.xlsx")
    code = code_of(k)
    truth = {"M111": True, "M222": False, "M333": False, "(no MRN) n1": True}
    labels = {code[m]: v for m, v in truth.items()}
    assert translate_verified(labels, read_design(k), wb_info(w)) == truth
    prov = provenance(read_design(k), res, POL, truth, d["Design ID"])
    assert prov["verified"], prov["reasons"]


@pytest.mark.parametrize("other", ["design", "cohort"])
def test_h1_wrong_key_is_refused(tmp_path, other):
    res = cohort()
    _s, _d, w, _k = export(tmp_path, res, ["a1", "b1"], "A.xlsx")
    if other == "design":                       # same cohort, another sample: RV-0001 is someone else there
        _s2, _d2, _w2, k2 = export(tmp_path, res, ["e1", "c1"], "B.xlsx")
    else:
        res2 = cohort(extra=[R("z1", "M999", "Possible", "2025-01-01")])
        _s2, _d2, _w2, k2 = export(tmp_path, res2, ["a1", "b1"], "C.xlsx")
    with pytest.raises(KeyMismatchError):
        translate_verified({"RV-0001": True, "RV-0002": False}, read_design(k2), wb_info(w))


def _edit_key(k, fn):
    wb = load_workbook(k)
    fn(wb)
    wb.save(k)


def test_h1_modified_mapping_refused(tmp_path):
    res = cohort()
    _s, _d, w, k = export(tmp_path, res, ["a1", "b1"], "A.xlsx")

    def swap(wb):                               # swap the patients behind RV-0001 and RV-0002
        cw = wb["Crosswalk"]
        rows = [r for r in cw.iter_rows(min_row=2) if r[3].value in (None, "")]
        rows[0][1].value, rows[1][1].value = rows[1][1].value, rows[0][1].value
    _edit_key(k, swap)
    with pytest.raises(KeyMismatchError, match="changed after export"):
        translate_verified({"RV-0001": True}, read_design(k), wb_info(w))


@pytest.mark.parametrize("field", ["Design ID", MAPPING_DIGEST, "Cohort fingerprint"])
def test_h1_modified_key_provenance_refused(tmp_path, field):
    res = cohort()
    _s, _d, w, k = export(tmp_path, res, ["a1", "b1"], "A.xlsx")

    def edit(wb):
        for r in wb["Sampling design"].iter_rows():
            if r[0].value == field:
                r[1].value = "EDITED0000"
    _edit_key(k, edit)
    with pytest.raises(KeyMismatchError):
        translate_verified({"RV-0001": True}, read_design(k), wb_info(w))


def test_h1_missing_provenance_refused(tmp_path):
    res = cohort()
    _s, _d, w, k = export(tmp_path, res, ["a1", "b1"], "A.xlsx")
    info = wb_info(w)
    with pytest.raises(KeyMismatchError, match="no mapping digest"):
        translate_verified({"RV-0001": True}, read_design(k), {**info, MAPPING_DIGEST: ""})
    d = read_design(k)
    d.pop(MAPPING_DIGEST)
    with pytest.raises(KeyMismatchError, match="no mapping provenance"):
        translate_verified({"RV-0001": True}, d, info)
    d = read_design(k)
    d.pop(MAPPING_DIGEST)                       # 1.8.5 release-candidate pair: codes, no digest anywhere
    with pytest.raises(KeyMismatchError, match="1.8.5"):
        translate_verified({"RV-0001": True}, d, {**info, MAPPING_DIGEST: ""})


def test_h1_reordered_rows_still_match(tmp_path):
    res = cohort()
    _s, _d, w, k = export(tmp_path, res, ["a1", "b1", "c1", "n1"], "A.xlsx")
    code = code_of(k)

    def shuffle(wb):
        cw = wb["Crosswalk"]
        vals = [[c.value for c in r] for r in cw.iter_rows(min_row=2)]
        random.Random(3).shuffle(vals)
        for r, v in zip(cw.iter_rows(min_row=2), vals):
            for c, x in zip(r, v):
                c.value = x
    _edit_key(k, shuffle)
    info = wb_info(w)
    info["ids"] = list(reversed(info["ids"]))             # whole rows reordered (1.8.8: ID and row check together)
    info["rows"] = list(reversed(info["rows"]))
    out = translate_verified({code["M111"]: True, code["(no MRN) n1"]: False}, read_design(k), info)
    assert out == {"M111": True, "(no MRN) n1": False}


def test_h1_duplicate_unknown_missing_ids_refused(tmp_path):
    res = cohort()
    _s, _d, w, k = export(tmp_path, res, ["a1", "b1", "c1"], "A.xlsx")
    d, info = read_design(k), wb_info(w)
    rows = info["rows"]                                     # 1.8.8: rows carry (Review ID, row check)
    dup = rows + [rows[0]]
    with pytest.raises(KeyMismatchError, match="more than one row"):
        translate_verified({}, d, {**info, "rows": dup, "ids": [a for a, _ in dup]})
    unk = rows[:-1] + [("RV-0099", rows[-1][1])]
    with pytest.raises(KeyMismatchError, match="do not match"):
        translate_verified({}, d, {**info, "rows": unk, "ids": [a for a, _ in unk]})
    with pytest.raises(KeyMismatchError, match="missing"):
        translate_verified({}, d, {**info, "rows": rows[:-1], "ids": info["ids"][:-1]})
    with pytest.raises(KeyMismatchError, match="not review codes"):
        translate_verified({"RV-0099": True}, d, info)


def test_h1_legacy_mrn_pair_unchanged():
    legacy = {"Design ID": "OLD", "crosswalk_rows": []}         # 1.8.4 key: no crosswalk, no digest
    assert translate_verified({"M111": True}, legacy, {"Design ID": "OLD"}) == {"M111": True}


def test_h1_report_level_pair(tmp_path):
    res = cohort()
    s, d = design_for(res, ["a1", "c1"], unit="report")
    w, k = export_review(s, tmp_path / "rep.xlsx", d)
    info = wb_info(w, "Review")
    assert translate_verified({info["ids"][0]: True}, read_design(k), info) == {"R:a1": True}


# ---- H1 through the GUI handler: nothing changes on refusal --------------------------------------------------
gui = None


def _gui():
    global gui
    if gui is None:
        gui = pytest.importorskip("accio.gui", reason="tkinter / customtkinter not installed")
    return gui


class _Btn:
    def configure(self, **k):
        pass


def _app(monkeypatch, res, msgs):
    g = _gui()
    app = g.AccioApp.__new__(g.AccioApp)        # no window: only the handlers are exercised
    app.results, app.run_info = res, {"Duplicate policy (research analyses)": POL}
    app.current_profile = lambda: None
    app.val, app.labels1 = {"sentinel": True}, {"previous": True}
    app.val_save_btn = app.rater2_btn = app.learn_btn = _Btn()
    app.saved = []
    app._autosave = lambda: app.saved.append(True)
    app._show_validation = lambda: None
    for n in ("showerror", "showinfo", "showwarning"):
        monkeypatch.setattr(g.messagebox, n, lambda *a, n=n, **k: msgs.append((n, " ".join(map(str, a)))))
    monkeypatch.setattr(g, "open_path", lambda p: msgs.append(("open", p)))
    monkeypatch.setattr(g.messagebox, "askyesno", lambda *a, **k: True)     # 1.8.7: privacy review confirmed
    monkeypatch.setattr(g, "run_options", lambda: {})
    # 1.8.8: the reviewer-name prompt is answered with one reviewer; settings stay in memory (never the real profile)
    monkeypatch.setattr(g.simpledialog, "askstring", lambda *a, **k: "Reviewer 1")
    store = {}
    monkeypatch.setattr(g, "load_settings", lambda: dict(store))
    monkeypatch.setattr(g, "save_settings", lambda **kw: store.update(kw))
    # 1.8.8 F7: the passage-level privacy review is answered by redacting every flagged passage
    monkeypatch.setattr(g.AccioApp, "privacy_review", lambda self, items: {
        "decisions": {i["key"]: {"action": "redact"} for i in items}, "acknowledged_by": "tester"}, raising=False)
    return app


@pytest.mark.parametrize("case", ["wrong design", "no key", "edited key"])
def test_h1_gui_refuses_and_changes_nothing(tmp_path, monkeypatch, case):
    res = cohort()
    _s, d, w, k = export(tmp_path, res, ["a1", "b1"], "A.xlsx")
    _s2, _d2, _w2, k2 = export(tmp_path, res, ["e1", "c1"], "B.xlsx")
    if case == "edited key":
        _edit_key(k, lambda wb: [setattr(r[1], "value", "M444") for r in wb["Crosswalk"].iter_rows(min_row=2)
                                 if r[0].value == "RV-0001"])
    msgs = []
    app = _app(monkeypatch, res, msgs)
    g = _gui()
    monkeypatch.setattr(g.filedialog, "askopenfilename",
                        lambda **kw: {"wrong design": str(k2), "no key": "", "edited key": str(k)}[case])
    monkeypatch.setattr(g.services, "validate", lambda *a, **kw: pytest.fail("metrics computed from an unverified mapping"))
    app._labels_loaded({"RV-0001": True, "RV-0002": False}, REVIEW_ID, 0, DESIGN_ACCIO, d["Design ID"],
                       workbook=wb_info(w))
    assert [m[0] for m in msgs] == ["showerror"] and "NOT loaded" in msgs[0][1]
    assert app.val == {"sentinel": True} and app.labels1 == {"previous": True} and not app.saved


def test_h1_gui_correct_pair_loads(tmp_path, monkeypatch):
    res = cohort()
    _s, d, w, k = export(tmp_path, res, ["a1", "b1"], "A.xlsx")
    code = code_of(k)
    msgs = []
    app = _app(monkeypatch, res, msgs)
    monkeypatch.setattr(_gui().filedialog, "askopenfilename", lambda **kw: str(k))
    app._labels_loaded({code["M111"]: True, code["M222"]: False}, REVIEW_ID, 0, DESIGN_ACCIO, d["Design ID"],
                       workbook=wb_info(w))
    assert app.labels1 == {"M111": True, "M222": False} and app.val["matched"] == 2 and app.saved
    assert app.val["design"].endswith(f"verified (design {d['Design ID']})")


# ============================ M1 ============================================================================
def _ineligible(s, d, r, p):
    dup = next(x for x in r if x.source == "x1")             # confirmed duplicate: not eligible
    d2 = sampling_design(r, [dup], {"Likely": 1}, 1, "patient", p)
    return [dup], d2, r, p


REFUSALS = {
    "missing design": lambda s, d, r, p: (s, None, r, p),
    "missing results": lambda s, d, r, p: (s, d, None, p),
    "missing policy": lambda s, d, r, p: (s, d, r, None),
    "mismatched policy": lambda s, d, r, p: (s, d, r, "include_all"),
    "cohort mismatch": lambda s, d, r, p: (s, d, r[:-2], p),
    "ineligible sampled report": _ineligible,
}


@pytest.mark.parametrize("case", list(REFUSALS))
def test_m1_gui_shows_refusal_and_no_success(tmp_path, monkeypatch, case):
    g = _gui()
    res = cohort()
    msgs = []
    app = _app(monkeypatch, res, msgs)
    out = tmp_path / "review.xlsx"
    monkeypatch.setattr(g.filedialog, "asksaveasfilename", lambda **kw: str(out))
    real = g.services.export_review

    def broken(sample, path, design, results, policy, **kw):
        return real(*REFUSALS[case](sample, design, results, policy)[:1], path,
                    *REFUSALS[case](sample, design, results, policy)[1:], **kw)
    monkeypatch.setattr(g.services, "export_review", broken)
    app.make_review_sample()
    assert [m[0] for m in msgs] == ["showerror"], msgs           # no success message, nothing opened
    assert "NOT created" in msgs[0][1] and "Reason:" in msgs[0][1]
    assert not out.exists() and not list(tmp_path.glob("*key*"))
    monkeypatch.setattr(g.services, "export_review", real)                # the project is still usable
    msgs.clear()
    app.make_review_sample()
    assert [m[0] for m in msgs] == ["showinfo", "open"] and out.exists()


# ============================ M2 ============================================================================
def test_m2_exact_sample_ok_and_design_untouched(tmp_path):
    res = cohort()
    s, d = design_for(res, ["a1", "b1", "n1", "n2"])
    before = copy.deepcopy(d)
    w, _k = export_review(s, tmp_path / "ok.xlsx", d, res, POL)
    assert d == before                                           # caller's design not changed
    pl = list(load_workbook(w)["Patient labels"].iter_rows(min_row=2, values_only=True))
    assert [r[2] for r in pl] == [3, 1, 1, 1]                    # M111: all 3 reports; n1, n2 separate units
    export_review(list(reversed(s)), tmp_path / "rev.xlsx", d, res, POL)   # order is not identity


@pytest.mark.parametrize("case", ["missing", "extra", "duplicate patient", "duplicate report", "other sample"])
def test_m2_sample_must_equal_design(tmp_path, case):
    res = cohort()
    by = {r.source: r for r in res}
    s, d = design_for(res, ["a1", "b1"])
    bad = {"missing": s[:1], "extra": s + [by["c1"]], "duplicate patient": s + [by["a2"]],
           "duplicate report": s + [s[0]], "other sample": [by["c1"], by["e1"]]}[case]
    with pytest.raises(ReviewExportError):
        export_review(bad, tmp_path / "x.xlsx", d, res, POL)
    assert not (tmp_path / "x.xlsx").exists()


def test_m2_duplicate_patient_even_if_design_lists_it_twice(tmp_path):
    res = cohort()
    by = {r.source: r for r in res}
    s = [by["a1"], by["a2"]]                                     # two reports of the same patient
    d = sampling_design(res, s, {"Likely": 1, "Unlikely": 1}, 1, "patient", POL)
    with pytest.raises(ReviewExportError, match="more than once"):
        export_review(s, tmp_path / "x.xlsx", d, res, POL)


@pytest.mark.parametrize("mutate", [
    lambda d: d.__setitem__("Design ID", "000000000000"),
    lambda d: d.__setitem__("Unit", "report"),
    lambda d: d["sampled"].append("M444"),
    lambda d: d["strata"][0].__setitem__("Eligible", 99),
    lambda d: d.__setitem__("Policy", "include_all"),
])
def test_m2_design_changed_after_sampling_refused(tmp_path, mutate):
    res = cohort()
    s, d = design_for(res, ["a1", "b1"])
    mutate(d)
    with pytest.raises(ReviewExportError):
        export_review(s, tmp_path / "x.xlsx", d, res, d.get("Policy", POL))


def test_m2_wrong_cohort_and_changed_policy_refused(tmp_path):
    res = cohort()
    s, d = design_for(res, ["a1", "b1"])
    with pytest.raises(ReviewExportError, match="fingerprint"):
        export_review(s, tmp_path / "x.xlsx", d, res[:-2], POL)
    with pytest.raises(ReviewExportError, match="policy"):
        export_review(s, tmp_path / "x.xlsx", d, res, "include_all")


def test_m2_no_mrn_units_stay_distinct(tmp_path):
    res = cohort()
    s, d = design_for(res, ["n1", "n2"])
    w, k = export_review(s, tmp_path / "n.xlsx", d, res, POL)
    assert sorted(read_design(k)["crosswalk"].values()) == ["(no MRN) n1", "(no MRN) n2"]


def test_end_to_end_weighted_after_verified_translation(tmp_path):
    res = cohort()
    s, d, w, k = export(tmp_path, res, ["a1", "b1", "c1", "e1", "n1", "n2"], "E.xlsx")
    code = code_of(k)
    truth = {"M111": True, "M222": True, "M333": False, "M444": False, "(no MRN) n1": True, "(no MRN) n2": False}
    labels = translate_verified({code[m]: v for m, v in truth.items()}, read_design(k), wb_info(w))
    prov = provenance(read_design(k), res, POL, labels, d["Design ID"])
    v = validate(res, labels, REVIEW_ID, POL, DESIGN_ACCIO, prov)
    assert prov["verified"] and v["matched"] == 6 and v["weighted"]
