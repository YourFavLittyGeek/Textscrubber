"""1.8.8 F3: reference standard (approved decision Q4, option A) and the verified adjudication round trip.
Synthetic data only. Nothing is ever decided automatically; unresolved units are never negative."""
import itertools

import pytest
from openpyxl import load_workbook

from accio.export import ReviewExportError, export_adjudication
from accio.reference import (CHOICES, REF_ADJ, REF_AGREED, REF_R1, REF_R2, REF_SINGLE, AdjudicationError,
                             adjudication_units, import_adjudication, reference_states, reference_table, rule)
from accio.research import rater_agreement
from test_agreement_187 import _load_both, st
from test_integrity_186 import _gui

S = ("Positive", "Negative", "Indeterminate", "Missing", "Invalid")


# ---- Q4 rules table: all 25 combinations ----------------------------------------------------------------------
@pytest.mark.parametrize("a,b", list(itertools.product(S, S)))
def test_q4_rule_for_every_combination(a, b):
    got = rule(a, b)
    if a == b and a in S[:3]:
        assert got == "agreed"                      # P/P, N/N, I/I (agreed indeterminate stays indeterminate)
    elif a == b == "Missing":
        assert got == "unresolved"                  # nobody answered
    else:
        assert got == "adjudication"                # every disagreement, missing or invalid answer


def _ag():
    # u1 P/P, u2 N/N, u3 I/I, u4 P/N, u5 P/I, u6 N/I, u7 missing/P, u8 missing/missing, u9 invalid/N
    s1 = st({"u1": "P", "u2": "N", "u3": "I", "u4": "P", "u5": "P", "u6": "N", "u7": "", "u8": "", "u9": "?"})
    s2 = st({"u1": "P", "u2": "N", "u3": "I", "u4": "N", "u5": "I", "u6": "I", "u7": "P", "u8": "", "u9": "N"})
    units = [f"u{i}" for i in range(1, 10)]
    return s1, s2, rater_agreement(s1, s2, units)


def test_reference_table_sources_without_adjudication():
    _s1, _s2, ag = _ag()
    t = {r["unit"]: r for r in reference_table(ag)}
    assert [t[u]["final"] for u in ("U1", "U2", "U3")] == ["P", "N", "I"]
    assert all(t[u]["source"] == "agreed (both reviewers)" for u in ("U1", "U2", "U3"))
    assert all(t[f"U{i}"]["final"] is None for i in range(4, 10))
    assert t["U8"]["source"] == "unresolved (no reviewer answered)"
    assert "invalid" in t["U9"]["source"]
    assert adjudication_units(ag) == ["U4", "U5", "U6", "U7", "U9"]   # u8 (nobody answered) is not sent


def test_reference_states_never_substitute_and_unresolved_is_not_negative():
    s1, s2, ag = _ag()
    adj = {"U4": {"status": "adjudicated", "final": "N", "reason": "r", "date": "", "adjudicator": "X"},
           "U5": {"status": "not adjudicated", "final": None, "reason": "", "date": "", "adjudicator": ""}}
    table = reference_table(ag, adj)
    agreed, d1 = reference_states(REF_AGREED, s1, s2, table, True)
    assert agreed["labels"] == {"U1": True, "U2": False} and agreed["indeterminate"] == {"U3"}
    assert d1["Reference standard"] == REF_AGREED and d1["Unresolved units"] == 5
    adjd, d2 = reference_states(REF_ADJ, s1, s2, table, True)
    assert adjd["labels"] == {"U1": True, "U2": False, "U4": False} and adjd["indeterminate"] == {"U3"}
    assert "1 adjudicated" in d2["Final labels by source"] and d2["Unresolved units"] == 5
    for unresolved in ("U5", "U6", "U7", "U8", "U9"):
        assert unresolved not in adjd["labels"]                    # left out, never negative
    r2, d3 = reference_states(REF_R2, s1, s2, table, True)
    assert r2 is s2 and d3["Reference standard"] == REF_R2
    with pytest.raises(ValueError, match="No adjudication"):
        reference_states(REF_ADJ, s1, s2, reference_table(ag), False)
    with pytest.raises(ValueError, match="Choose"):
        reference_states("", s1, s2, table, True)


# ---- the full GUI round trip -----------------------------------------------------------------------------------
# five units (sorted codes): P/P, N/N, I/P, P/N, ''/'' -> agreed 2, adjudication 2, unresolved 1
A1, A2 = ["P", "N", "I", "P", ""], ["P", "N", "P", "N", ""]


def _setup(tmp_path, monkeypatch):
    app, msgs, k = _load_both(tmp_path, monkeypatch, A1, A2)
    assert not [m for m in msgs if m[0] == "showerror"], msgs
    out = tmp_path / "adj.xlsx"
    g = _gui()
    monkeypatch.setattr(g.filedialog, "asksaveasfilename", lambda **kw: str(out))
    app.save_adjudication()
    return app, msgs, out, g


def _rows(path):
    wb = load_workbook(path)
    ws = wb["Adjudication"]
    h = [c.value for c in ws[1]]
    return wb, ws, h


def _decide(path, decisions, dst=None):
    """decisions {(r1 label, r2 label): (status, final, reason)}"""
    wb, ws, h = _rows(path)
    for row in ws.iter_rows(min_row=2):
        key = (row[h.index("Reviewer 1 label")].value, row[h.index("Reviewer 2 label")].value)
        if key in decisions:
            status, final, reason = decisions[key]
            row[h.index("Adjudication status")].value = status
            row[h.index("Final adjudicated label (1 / 0 / I)")].value = final
            row[h.index("Reason for the final label")].value = reason
            row[h.index("Date adjudicated")].value = "2026-12-01"
            row[h.index("Adjudicator")].value = "Dr C"
    wb.save(dst or path)
    return dst or path


DONE = {("Indeterminate", "Positive"): ("adjudicated", 1, "aneurysm clearly described on re-reading"),
        ("Positive", "Negative"): ("not adjudicated", None, "")}


def test_adjudication_round_trip_and_explicit_reference(tmp_path, monkeypatch):
    app, msgs, out, g = _setup(tmp_path, monkeypatch)
    _wb, ws, h = _rows(out)
    assert ws.max_row == 3                                         # I/P and P/N only; ''/'' stays unresolved
    # saving the validation report is refused until a reference is chosen
    msgs.clear()
    app.save_validation = g.AccioApp.save_validation.__get__(app)
    app.current_profile = lambda: object()
    app.save_validation()
    assert msgs[-1][0] == "showerror" and "choose the reference standard" in msgs[-1][1]
    _decide(out, DONE)
    monkeypatch.setattr(g.filedialog, "askopenfilename", lambda **kw: str(out))
    app.load_adjudication()
    assert msgs[-1][0] == "showinfo" and "1 unit(s) decided, 1 left unresolved" in msgs[-1][1]
    assert app.set_reference(REF_ADJ)
    table = {r["unit"].upper(): r for r in app.val["reference_table"]}
    assert table["M333"]["final"] == "P" and table["M333"]["source"] == "adjudicated"
    assert table["M333"]["reason"].startswith("aneurysm") and table["M333"]["adjudicator"] == "Dr C"
    assert table["M444"]["final"] is None and "did not decide" in table["M444"]["source"]
    assert table["M111"]["source"] == "agreed (both reviewers)"
    assert app.val["reference"]["Reference standard"] == REF_ADJ
    labels = {k.upper(): v for k, v in app.labels1.items()}         # reviewer 1's originals are untouched
    assert labels["M444"] is True and "M333" not in labels
    # the validation workbook names the reference and lists every final label's source
    from accio.export import export_validation
    p = export_validation(app.val, _P(), tmp_path / "v.xlsx")
    wbv = load_workbook(p)
    text = [r for r in wbv["Validation"].iter_rows(values_only=True) if r and r[0] == "Reference standard"]
    assert text and text[0][1] == REF_ADJ
    srcs = {r[0].upper(): r[4] for r in wbv["Reference standard"].iter_rows(min_row=2, values_only=True)}
    assert srcs["M333"] == "adjudicated" and srcs["M111"] == "agreed (both reviewers)"


class _P:
    """Only the profile name is used by the validation workbook."""
    name = "t"


@pytest.mark.parametrize("choice", CHOICES)
def test_every_reference_choice_is_disclosed(tmp_path, monkeypatch, choice):
    app, msgs, out, g = _setup(tmp_path, monkeypatch)
    if choice == REF_ADJ:
        _decide(out, DONE)
        monkeypatch.setattr(g.filedialog, "askopenfilename", lambda **kw: str(out))
        app.load_adjudication()
    assert app.set_reference(choice)
    assert app.val["reference"]["Reference standard"] == choice


def test_single_reviewer_report_says_so(tmp_path, monkeypatch):
    from test_agreement_187 import _fill, _read
    from test_integrity_186 import _app, cohort, export
    from accio.research import DESIGN_ACCIO, REVIEW_ID, read_design
    res = cohort()
    _s, _d, w, k = export(tmp_path, res, ["a1", "b1"], "R.xlsx")
    msgs = []
    app = _app(monkeypatch, res, msgs)
    monkeypatch.setattr(_gui().filedialog, "askopenfilename", lambda **kw: str(k))
    codes = sorted(read_design(k)["crosswalk"])
    s1, i1 = _read(_fill(w, tmp_path / "r1.xlsx", {codes[0].upper(): "P", codes[1].upper(): "N"}))
    app._labels_loaded(s1["labels"], REVIEW_ID, 0, DESIGN_ACCIO, i1["Design ID"], workbook=i1, states=s1)
    assert app.val["reference"]["Reference standard"] == REF_SINGLE


# ---- import refusals (all-or-nothing) -------------------------------------------------------------------------
def _mutate(out, fn):
    wb, ws, h = _rows(out)
    fn(wb, ws, h)
    wb.save(out)


def _col(h, name):
    return h.index(name)


CASES = {
    "pending left": lambda wb, ws, h: ws.cell(row=2, column=_col(h, "Adjudication status") + 1, value="pending"),
    "no reason": lambda wb, ws, h: [setattr(ws.cell(row=r, column=_col(h, "Reason for the final label") + 1),
                                            "value", None) for r in (2, 3)],   # (cell(value=None) sets nothing)
    "bad final": lambda wb, ws, h: [ws.cell(row=r, column=_col(h, "Final adjudicated label (1 / 0 / I)") + 1,
                                            value="yes") for r in (2, 3)
                                    if ws.cell(row=r, column=_col(h, "Adjudication status") + 1).value == "adjudicated"],
    "reviewer label edited": lambda wb, ws, h: ws.cell(row=2, column=_col(h, "Reviewer 1 label") + 1, value="Negative"),
    "id column sorted alone": lambda wb, ws, h: _swap_ids(ws, h),
    "row deleted": lambda wb, ws, h: ws.delete_rows(3),
    "row duplicated": lambda wb, ws, h: ws.append([c.value for c in ws[2]]),
    "unknown row": lambda wb, ws, h: ws.append(["RV-9999", "ABCD-EFGH", "Positive", "Negative", "", "",
                                                "adjudicated", 1, "x", "", ""]),
    "column renamed": lambda wb, ws, h: ws.cell(row=1, column=_col(h, "Reason for the final label") + 1, value="Why"),
    "final with not adjudicated": lambda wb, ws, h: [
        ws.cell(row=r, column=_col(h, "Final adjudicated label (1 / 0 / I)") + 1, value=0) for r in (2, 3)
        if ws.cell(row=r, column=_col(h, "Adjudication status") + 1).value == "not adjudicated"],
    "adjudication id changed": lambda wb, ws, h: _about(wb, "Adjudication ID", "20260101-DEADBEEF"),
    "design id changed": lambda wb, ws, h: _about(wb, "Design ID", "other"),
}


def _swap_ids(ws, h):
    i = _col(h, "Review ID") + 1
    a, b = ws.cell(row=2, column=i).value, ws.cell(row=3, column=i).value
    ws.cell(row=2, column=i, value=b)
    ws.cell(row=3, column=i, value=a)


def _about(wb, k, v):
    for row in wb["About"].iter_rows():
        if row[0].value == k:
            row[1].value = v


@pytest.mark.parametrize("case", list(CASES))
def test_invalid_adjudication_refused_and_nothing_changes(tmp_path, monkeypatch, case):
    app, msgs, out, g = _setup(tmp_path, monkeypatch)
    _decide(out, DONE)
    _mutate(out, CASES[case])
    before = (app.val, app.labels1, app.__dict__.get("adjudication"))
    monkeypatch.setattr(g.filedialog, "askopenfilename", lambda **kw: str(out))
    msgs.clear()
    app.load_adjudication()
    assert msgs and msgs[-1][0] == "showerror", msgs
    assert any(x in msgs[-1][1] for x in ("NOT imported", "not created by this Accio", "another review design",
                                          "columns were changed")), msgs[-1][1]
    assert (app.val, app.labels1, app.__dict__.get("adjudication")) == before


def test_import_function_rejects_other_design(tmp_path, monkeypatch):
    app, _m, out, _g = _setup(tmp_path, monkeypatch)
    _decide(out, DONE)
    with pytest.raises(AdjudicationError, match="another review design"):
        import_adjudication(out, "some-other-design")


def test_whole_row_sort_of_adjudication_is_accepted(tmp_path, monkeypatch):
    app, msgs, out, g = _setup(tmp_path, monkeypatch)
    _decide(out, DONE)
    wb, ws, h = _rows(out)
    vals = [[c.value for c in r] for r in ws.iter_rows(min_row=2)]
    for r, v in zip(ws.iter_rows(min_row=2), reversed(vals)):
        for c, x in zip(r, v):
            c.value = x
    wb.save(out)
    monkeypatch.setattr(g.filedialog, "askopenfilename", lambda **kw: str(out))
    app.load_adjudication()
    assert msgs[-1][0] == "showinfo"


def test_adjudication_export_is_transactional_and_scans_notes(tmp_path, monkeypatch):
    import openpyxl
    s1 = st({"u1": "P", "u2": "N"})
    s2 = st({"u1": "N", "u2": "N"})
    ag = rater_agreement(s1, s2, ["u1", "u2"])
    out = export_adjudication(ag, tmp_path / "a.xlsx", str, "D1", notes1={"U1": "call Dr Smith at 555-123-4567"})
    assert out.privacy_flags >= 1
    real = openpyxl.Workbook.save

    def boom(self, p):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(openpyxl.Workbook, "save", boom)
    before = (tmp_path / "a.xlsx").read_bytes()
    with pytest.raises(ReviewExportError, match="nothing was changed"):
        export_adjudication(ag, tmp_path / "a.xlsx", str, "D1", overwrite=True)
    monkeypatch.setattr(openpyxl.Workbook, "save", real)
    assert (tmp_path / "a.xlsx").read_bytes() == before
    from accio.transact import list_incomplete
    assert list_incomplete() == []


def test_reference_choices_listed():
    assert CHOICES == (REF_R1, REF_R2, REF_AGREED, REF_ADJ)
