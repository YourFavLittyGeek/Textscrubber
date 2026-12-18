"""1.8.8 F2: every named reviewer labels their OWN workbook copy. The same file, the same copy or the same reviewer
can never be counted as two independent reviews; identical answers from two different copies are allowed.
Synthetic data only."""
import pytest
from openpyxl import load_workbook

from accio.export import ReviewExportError, export_review, reviewer_names, reviewer_paths
from accio.research import (COPY_ID, DESIGN_ACCIO, REVIEW_ID, REVIEWER, KeyMismatchError, duplicate_submission,
                            read_design, read_review_workbook, translate_verified)
from test_agreement_187 import _fill, _read
from test_integrity_186 import POL, _app, _gui, cohort, design_for

PICKS = ["a1", "b1", "c1", "e1", "n1"]


def _two(tmp_path, names=("Dr A", "Dr B")):
    res = cohort()
    s, d = design_for(res, PICKS)
    _w, k = export_review(s, tmp_path / "R.xlsx", d, res, POL, reviewers=list(names))
    return res, reviewer_paths(tmp_path / "R.xlsx", list(names)), k


def test_one_workbook_per_reviewer_with_distinct_identity(tmp_path):
    _res, (w1, w2), k = _two(tmp_path)
    assert w1.name == "R - Dr A.xlsx" and w2.name == "R - Dr B.xlsx"
    i1, i2 = read_review_workbook(w1), read_review_workbook(w2)
    assert i1[REVIEWER] == "Dr A" and i2[REVIEWER] == "Dr B"
    assert i1[COPY_ID] and i2[COPY_ID] and i1[COPY_ID] != i2[COPY_ID]
    assert i1["ids"] == i2["ids"]                                         # same review codes, same order
    assert not {t for _a, t in i1["rows"]} & {t for _a, t in i2["rows"]}  # different row check codes
    d = read_design(k)
    assert set(d["copies"]) == {i1[COPY_ID], i2[COPY_ID]} and len(d["copies_rows"]) == 2 * len(PICKS)
    for info in (i1, i2):                                                # each copy verifies against the key
        translate_verified({a: True for a in info["ids"]}, d, info)


def test_single_reviewer_default_keeps_the_chosen_name(tmp_path):
    res = cohort()
    s, d = design_for(res, PICKS)
    w, _k = export_review(s, tmp_path / "R.xlsx", d, res, POL)
    assert w == tmp_path / "R.xlsx" and read_review_workbook(w)[REVIEWER] == "Reviewer 1"


@pytest.mark.parametrize("names,match", [(["A", "a"], "same name"), (["A", ""], "name or initials"),
                                         (["A/B"], "cannot contain")])
def test_reviewer_names_validated(names, match):
    with pytest.raises(ReviewExportError, match=match):
        reviewer_names(names)


def _gui_two(tmp_path, monkeypatch, f1, f2, k, res):
    g = _gui()
    msgs = []
    app = _app(monkeypatch, res, msgs)
    monkeypatch.setattr(g.filedialog, "askopenfilename", lambda **kw: str(k))
    s1, i1 = _read(f1)
    i1["sha256"] = g._file_sha(f1)
    app._labels_loaded(s1["labels"], REVIEW_ID, 0, DESIGN_ACCIO, i1["Design ID"], workbook=i1, states=s1)
    assert not [m for m in msgs if m[0] == "showerror"], msgs
    s2, i2 = _read(f2)
    i2["sha256"] = g._file_sha(f2)
    app._rater2_loaded(s2["labels"], REVIEW_ID, 0, DESIGN_ACCIO, i2["Design ID"], workbook=i2, states=s2)
    return app, msgs


def _answers(k, vals):
    codes = sorted(read_design(k)["crosswalk"])
    return {c.upper(): v for c, v in zip(codes, vals)}


def test_same_file_loaded_twice_is_refused(tmp_path, monkeypatch):
    res, (w1, _w2), k = _two(tmp_path)
    f1 = _fill(w1, tmp_path / "a.xlsx", _answers(k, ["P", "N", "I", "P", "N"]))
    app, msgs = _gui_two(tmp_path, monkeypatch, f1, f1, k, res)
    assert msgs[-1][0] == "showerror" and "same file" in msgs[-1][1]
    assert "inter_rater" not in app.val                                   # no kappa of 1 from one review


def test_same_copy_resaved_is_refused(tmp_path, monkeypatch):
    res, (w1, _w2), k = _two(tmp_path)
    f1 = _fill(w1, tmp_path / "a.xlsx", _answers(k, ["P", "N", "I", "P", "N"]))
    f1b = _fill(w1, tmp_path / "a-again.xlsx", _answers(k, ["P", "N", "P", "P", "N"]))  # different bytes
    app, msgs = _gui_two(tmp_path, monkeypatch, f1, f1b, k, res)
    assert msgs[-1][0] == "showerror" and "same reviewer copy" in msgs[-1][1]
    assert "inter_rater" not in app.val


def test_identical_answers_from_two_copies_are_real_agreement(tmp_path, monkeypatch):
    res, (w1, w2), k = _two(tmp_path)
    ans = _answers(k, ["P", "N", "I", "P", "N"])
    app, msgs = _gui_two(tmp_path, monkeypatch, _fill(w1, tmp_path / "a.xlsx", ans),
                         _fill(w2, tmp_path / "b.xlsx", ans), k, res)
    assert not [m for m in msgs if m[0] == "showerror"], msgs
    ag = app.val["inter_rater"]
    assert ag["units"] == 5 and not ag["disagreements"]


def test_copy_id_swapped_on_about_sheet_is_refused(tmp_path):
    _res, (w1, w2), k = _two(tmp_path)
    other = read_review_workbook(w2)[COPY_ID]
    wb = load_workbook(w1)
    for row in wb["About"].iter_rows():
        if row[0].value == COPY_ID:
            row[1].value = other                                          # claims to be reviewer B's copy
        if row[0].value == REVIEWER:
            row[1].value = "Dr B"
    wb.save(tmp_path / "forged.xlsx")
    info = read_review_workbook(tmp_path / "forged.xlsx")
    with pytest.raises(KeyMismatchError, match="do not match"):           # its row checks are copy A's
        translate_verified({a: True for a in info["ids"]}, read_design(k), info)


@pytest.mark.parametrize("field,value,match", [(COPY_ID, "UNKNOWN12345", "not one of the reviewer copies"),
                                               (REVIEWER, "Someone else", "reviewer named"),
                                               (COPY_ID, None, "no reviewer copy ID")])
def test_about_identity_edits_refused(tmp_path, field, value, match):
    _res, (w1, _w2), k = _two(tmp_path)
    wb = load_workbook(w1)
    for row in wb["About"].iter_rows():
        if row[0].value == field:
            row[1].value = value
    wb.save(tmp_path / "edited.xlsx")
    info = read_review_workbook(tmp_path / "edited.xlsx")
    with pytest.raises(KeyMismatchError, match=match):
        translate_verified({a: True for a in info["ids"]}, read_design(k), info)


def test_copies_table_edited_in_key_is_refused(tmp_path):
    _res, (w1, _w2), k = _two(tmp_path)
    kb = load_workbook(k)
    kb["Reviewer copies"]["C2"] = "Dr Z"
    kb.save(k)
    info = read_review_workbook(w1)
    with pytest.raises(KeyMismatchError, match="changed after export"):
        translate_verified({a: True for a in info["ids"]}, read_design(k), info)


def test_duplicate_submission_rules():
    a = {"sha256": "x", COPY_ID: "C1", REVIEWER: "Dr A"}
    assert "same file" in duplicate_submission(a, {**a})
    assert "same reviewer copy" in duplicate_submission(a, {"sha256": "y", COPY_ID: "C1", REVIEWER: "Dr B"})
    assert "same reviewer" in duplicate_submission(a, {"sha256": "y", COPY_ID: "C2", REVIEWER: "dr a "})
    assert duplicate_submission(a, {"sha256": "y", COPY_ID: "C2", REVIEWER: "Dr B"}) == ""


def test_gui_export_asks_for_reviewers_and_writes_one_workbook_each(tmp_path, monkeypatch):
    g = _gui()
    msgs = []
    app = _app(monkeypatch, cohort(), msgs)
    monkeypatch.setattr(g.filedialog, "asksaveasfilename", lambda **kw: str(tmp_path / "rev.xlsx"))
    monkeypatch.setattr(g.simpledialog, "askstring", lambda *a, **k: "SA, TB")
    app.make_review_sample()
    assert [m[0] for m in msgs] == ["showinfo", "open"], msgs
    assert sorted(p.name for p in tmp_path.iterdir()) == ["rev - SA.xlsx", "rev - TB.xlsx"]
    assert "rev - SA.xlsx" in msgs[0][1] and "rev - TB.xlsx" in msgs[0][1]


def test_gui_export_cancelled_at_reviewer_prompt_writes_nothing(tmp_path, monkeypatch):
    g = _gui()
    msgs = []
    app = _app(monkeypatch, cohort(), msgs)
    monkeypatch.setattr(g.filedialog, "asksaveasfilename", lambda **kw: str(tmp_path / "rev.xlsx"))
    monkeypatch.setattr(g.simpledialog, "askstring", lambda *a, **k: None)
    app.make_review_sample()
    assert msgs == [] and list(tmp_path.iterdir()) == []
