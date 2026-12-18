"""1.8.8 F1: every imported reviewer label must stay on its own patient's row.
Synthetic data only. Labels are ASYMMETRIC (P, N, I, P, N) so that no permutation can pass by chance.
Spreadsheet operations are applied (a) to the saved .xlsx with openpyxl, exactly as Excel stores the result, and
(b) where LibreOffice is installed, by LibreOffice Calc itself (real sort of a single column / of whole rows).
Import goes through the production path: read_review_workbook / LabelsDialog.workbook_info -> translate_verified,
and the GUI handlers _labels_loaded / _rater2_loaded (no window) or the real LabelsDialog (needs a display)."""
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import pytest
from openpyxl import load_workbook

from accio.export import export_review
from accio.research import (DESIGN_ACCIO, REVIEW_ID, KeyMismatchError, collect_label_states, read_design,
                            read_review_workbook, translate_states, translate_verified)
from test_integrity_186 import POL, _app, _gui, cohort, design_for

PICKS = ["a1", "b1", "c1", "e1", "n1"]
TRUTH = {"M111": "P", "M222": "N", "M333": "I", "M444": "P", "(NO MRN) N1": "N"}     # asymmetric
VAL = {"P": 1, "N": 0, "I": "I"}
FIX = Path(__file__).parent / "fixtures" / "pre188"


def _pair(tmp_path, name="R.xlsx"):
    res = cohort()
    s, d = design_for(res, PICKS)
    w, k = export_review(s, tmp_path / name, d, res, POL)
    return res, w, k


def _pair2(tmp_path, name="R.xlsx"):
    """1.8.8 F2: one review sample, two named reviewer copies (each reviewer labels their own workbook)."""
    from accio.export import reviewer_paths
    res = cohort()
    s, d = design_for(res, PICKS)
    _w, k = export_review(s, tmp_path / name, d, res, POL, reviewers=["R1", "R2"])
    w1, w2 = reviewer_paths(tmp_path / name, ["R1", "R2"])
    return res, w1, w2, k


def _cols(ws):
    h = [c.value for c in ws[1]]
    return (h.index("Review ID"), h.index(next(x for x in h if str(x).startswith("Patient-level"))),
            h.index("Reviewer notes"), h.index("Row check (do not edit)") if "Row check (do not edit)" in h else None)


def _reviewed(w, k, dst, truth=TRUTH):
    """The reviewer's saved copy, answered per patient (via the key's crosswalk) with notes naming the patient."""
    cw = read_design(k)["crosswalk"]                  # normalised code -> internal id
    shutil.copy(w, dst)
    wb = load_workbook(dst)
    ws = wb["Patient labels"]
    ii, li, ni, _ti = _cols(ws)
    for row in ws.iter_rows(min_row=2):
        internal = cw[row[ii].value.upper()].upper()
        row[li].value = VAL[truth[internal]]
        row[ni].value = "note for " + internal
    wb.save(dst)
    return dst


def _edit(path, fn):
    wb = load_workbook(path)
    fn(wb["Patient labels"])
    wb.save(path)
    return path


def _column(ws, j):
    return [ws.cell(row=i, column=j + 1).value for i in range(2, ws.max_row + 1)]


def _set_column(ws, j, values):
    for i, v in enumerate(values, 2):
        ws.cell(row=i, column=j + 1).value = v


def _sort_rows(ws):
    """Excel / Calc "Sort" of the whole table (every column), descending by Review ID."""
    ii = _cols(ws)[0]
    rows = sorted(([c.value for c in r] for r in ws.iter_rows(min_row=2)), key=lambda v: v[ii], reverse=True)
    for r, v in zip(ws.iter_rows(min_row=2), rows):
        for c, x in zip(r, v):
            c.value = x


def _import(path, k):
    """Production import: label states from the sheet, identity from read_review_workbook, one verified translation."""
    wb = load_workbook(path)
    ws = wb["Patient labels"]
    ii, li, _ni, _ti = _cols(ws)
    states = collect_label_states((r[ii], r[li]) for r in ws.iter_rows(min_row=2, values_only=True))
    info = read_review_workbook(path, "Patient labels")
    return translate_states(states, read_design(k), info), info


def _as_truth(states):
    out = {k.upper(): ("P" if v else "N") for k, v in states["labels"].items()}
    out.update({k.upper(): "I" for k in states["indeterminate"]})
    return out


# ------------------------------------------------------------------ operations that must be ACCEPTED ----------
def test_unchanged_workbook_maps_every_patient_exactly(tmp_path):
    _res, w, k = _pair(tmp_path)
    st, _ = _import(_reviewed(w, k, tmp_path / "reviewed.xlsx"), k)
    assert _as_truth(st) == TRUTH


def test_whole_rows_sorted_accepted_with_exact_mapping(tmp_path):
    _res, w, k = _pair(tmp_path)
    p = _reviewed(w, k, tmp_path / "reviewed.xlsx")

    st, _ = _import(_edit(p, _sort_rows), k)
    assert _as_truth(st) == TRUTH


def test_contiguous_block_from_id_to_row_check_sorted_keeps_labels(tmp_path):
    """Spreadsheets sort ONE contiguous range. Review ID is left of the label and notes, the row check is right of
    them, so any sorted range holding both the ID and the row check also holds the label and notes."""
    _res, w, k = _pair(tmp_path)
    p = _reviewed(w, k, tmp_path / "reviewed.xlsx")

    def sort_block(ws):
        ii, _li, _ni, ti = _cols(ws)
        rows = [[c.value for c in r][ii:ti + 1] for r in ws.iter_rows(min_row=2)]
        rows.sort(key=lambda v: v[0], reverse=True)
        for i, v in enumerate(rows, 2):
            for j, x in enumerate(v):
                ws.cell(row=i, column=ii + 1 + j).value = x
    st, _ = _import(_edit(p, sort_block), k)
    assert _as_truth(st) == TRUTH


def test_label_and_note_edits_accepted(tmp_path):
    _res, w, k = _pair(tmp_path)
    p = _reviewed(w, k, tmp_path / "reviewed.xlsx")
    cw = read_design(k)["crosswalk"]

    def change(ws):
        ii, li, ni, _ti = _cols(ws)
        for row in ws.iter_rows(min_row=2):
            if cw[row[ii].value.upper()].upper() == "M222":
                row[li].value, row[ni].value = "I", "changed my mind"
    st, _ = _import(_edit(p, change), k)
    assert _as_truth(st) == {**TRUTH, "M222": "I"}


def test_copying_a_label_value_between_rows_is_an_answer_for_that_row(tmp_path):
    """Copying only label cells is the reviewer giving the same answer to another patient: it is accepted and
    attributed to the patient of the row it was pasted into (never to the source row's patient)."""
    _res, w, k = _pair(tmp_path)
    p = _reviewed(w, k, tmp_path / "reviewed.xlsx")
    cw = read_design(k)["crosswalk"]

    def copy_label(ws):
        ii, li, _ni, _ti = _cols(ws)
        rows = {cw[r[ii].value.upper()].upper(): r for r in ws.iter_rows(min_row=2)}
        rows["M222"][li].value = rows["M111"][li].value          # M111's "1" pasted onto M222's row
    st, _ = _import(_edit(p, copy_label), k)
    assert _as_truth(st) == {**TRUTH, "M222": "P"}


# ------------------------------------------------------------------ operations that must be REFUSED -----------
def _ids_only_sorted(ws):
    ii, *_ = _cols(ws)
    _set_column(ws, ii, sorted(_column(ws, ii), reverse=True))


def _swap(col_of):
    def f(ws):
        j = col_of(ws)
        v = _column(ws, j)
        v[0], v[2] = v[2], v[0]
        _set_column(ws, j, v)
    return f


def _set_cell(col_of, row, value):
    def f(ws):
        ws.cell(row=row, column=col_of(ws) + 1).value = value(ws) if callable(value) else value
    return f


def _copy_whole_row(ws):                              # row 2 pasted over row 4 (ID, label, notes, row check)
    for c_src, c_dst in zip(ws[2], ws[4]):
        c_dst.value = c_src.value


def _drop_row_check_column(ws):
    ws.delete_cols(_cols(ws)[3] + 1)


ID = lambda ws: _cols(ws)[0]          # noqa: E731
TOK = lambda ws: _cols(ws)[3]         # noqa: E731

REFUSED = {
    "Review ID column sorted alone": _ids_only_sorted,
    "two Review IDs swapped": _swap(ID),
    "two row check codes swapped": _swap(TOK),
    "row check deleted": _set_cell(TOK, 3, None),
    "row check duplicated": _set_cell(TOK, 3, lambda ws: ws.cell(row=2, column=TOK(ws) + 1).value),
    "Review ID duplicated": _set_cell(ID, 3, lambda ws: ws.cell(row=2, column=ID(ws) + 1).value),
    "Review ID changed": _set_cell(ID, 3, "RV-0042"),
    "row check changed": _set_cell(TOK, 3, "ZZZZ-9999"),
    "whole row copied over another": _copy_whole_row,
    "row check column removed": _drop_row_check_column,
}


@pytest.mark.parametrize("op", REFUSED)
def test_row_association_changes_are_refused(tmp_path, op):
    _res, w, k = _pair(tmp_path)
    p = _edit(_reviewed(w, k, tmp_path / "reviewed.xlsx"), REFUSED[op])
    with pytest.raises(KeyMismatchError):
        _import(p, k)


def test_refusal_message_is_actionable(tmp_path):
    _res, w, k = _pair(tmp_path)
    p = _edit(_reviewed(w, k, tmp_path / "reviewed.xlsx"), _ids_only_sorted)
    with pytest.raises(KeyMismatchError) as e:
        _import(p, k)
    m = str(e.value)
    assert "do not match" in m and "No labels were imported" in m and "re-export" in m


def test_about_sheet_without_row_integrity_version_refused(tmp_path):
    _res, w, k = _pair(tmp_path)
    p = _reviewed(w, k, tmp_path / "reviewed.xlsx")
    wb = load_workbook(p)
    for row in wb["About"].iter_rows():
        if row[0].value == "Row integrity version":
            row[1].value = None
    wb.save(p)
    with pytest.raises(KeyMismatchError, match="row-integrity version"):
        _import(p, k)


def test_ids_supplied_apart_from_their_rows_refused(tmp_path):
    """The verified (ID, row check) pairs and the ID list must be the same rows: a caller cannot pass the IDs of
    one order and the rows of another."""
    _res, w, k = _pair(tmp_path)
    info = read_review_workbook(_reviewed(w, k, tmp_path / "reviewed.xlsx"))
    with pytest.raises(KeyMismatchError, match="do not come from the checked rows"):
        translate_verified({}, read_design(k), {**info, "ids": list(reversed(info["ids"]))})


def test_pre_188_coded_package_refused_and_must_be_re_exported():
    """A genuine pair made by Accio 1.8.7 (tests/fixtures/pre188, synthetic): refused, no weaker fallback."""
    k, w = FIX / "key_1.8.7.xlsx", FIX / "review_1.8.7.xlsx"
    with pytest.raises(KeyMismatchError, match="made before Accio 1.8.8") as e:
        translate_verified({}, read_design(k), read_review_workbook(w))
    assert "Export a new review package" in str(e.value)


def test_export_writes_row_checks_only_to_the_reviewer_and_key(tmp_path):
    res, w, k = _pair(tmp_path)
    info = read_review_workbook(w)
    toks = [t for _a, t in info["rows"]]
    assert len(toks) == 5 and len(set(toks)) == 5 and all(t[0].isalpha() and t[4] == "-" for t in toks)
    assert info["Row integrity version"] == "1"
    mrns = {r.meta.get("MRN") for r in res if r.meta.get("MRN")}
    assert not any(m in t for t in toks for m in mrns)                      # unrelated to identifiers
    _res2, w2, _k2 = _pair(tmp_path, "S.xlsx")                               # every export: new random codes
    assert not set(toks) & {t for _a, t in read_review_workbook(w2)["rows"]}


# ------------------------------------------------------------------ GUI handlers, both reviewers ---------------
def _gui_load(tmp_path, monkeypatch, r1_path, r2_path, k, res):
    from accio.research import norm_id
    g = _gui()
    msgs = []
    app = _app(monkeypatch, res, msgs)
    monkeypatch.setattr(g.filedialog, "askopenfilename", lambda **kw: str(k))

    def load(path, handler):
        wb = load_workbook(path)
        ws = wb["Patient labels"]
        ii, li, ni, _ti = _cols(ws)
        rows = list(ws.iter_rows(min_row=2, values_only=True))
        st = collect_label_states((r[ii], r[li]) for r in rows)
        info = {**read_review_workbook(path, "Patient labels"),
                "notes": {norm_id(r[ii]): r[ni] for r in rows if r[ni]}}
        handler(st["labels"], REVIEW_ID, 0, DESIGN_ACCIO, info["Design ID"], workbook=info, states=st)
    load(r1_path, app._labels_loaded)
    if r2_path:
        load(r2_path, app._rater2_loaded)
    return app, msgs


def test_gui_reviewer1_id_only_sort_refused_and_nothing_imported(tmp_path, monkeypatch):
    res, w, k = _pair(tmp_path)
    p = _edit(_reviewed(w, k, tmp_path / "r1.xlsx"), _ids_only_sorted)
    app, msgs = _gui_load(tmp_path, monkeypatch, p, None, k, res)
    assert [m for m in msgs if m[0] == "showerror"] and "do not match" in msgs[0][1]
    assert app.val == {"sentinel": True} and app.labels1 == {"previous": True} and app.saved == []
    assert "rater1" not in app.__dict__


def test_gui_reviewer1_whole_row_sort_loads_exact_labels(tmp_path, monkeypatch):
    res, w, k = _pair(tmp_path)
    p = _reviewed(w, k, tmp_path / "r1.xlsx")

    app, msgs = _gui_load(tmp_path, monkeypatch, _edit(p, _sort_rows), None, k, res)
    assert not [m for m in msgs if m[0] == "showerror"]
    got = {kk.upper(): ("P" if v else "N") for kk, v in app.labels1.items()}
    assert got == {kk: v for kk, v in TRUTH.items() if v != "I"}
    assert {x.upper() for x in app.rater1["states"]["indeterminate"]} == {"M333"}


def test_gui_reviewer2_id_only_sort_refused_comparison_unchanged(tmp_path, monkeypatch):
    res, w, w2, k = _pair2(tmp_path)
    r1 = _reviewed(w, k, tmp_path / "r1.xlsx")
    r2 = _edit(_reviewed(w2, k, tmp_path / "r2.xlsx"), _ids_only_sorted)
    app, msgs = _gui_load(tmp_path, monkeypatch, r1, r2, k, res)
    errs = [m for m in msgs if m[0] == "showerror"]
    assert errs and "do not match" in errs[0][1] and "inter_rater" not in app.val


def test_gui_reviewer2_whole_row_sort_compared_per_patient(tmp_path, monkeypatch):
    res, w, w2, k = _pair2(tmp_path)
    r1 = _reviewed(w, k, tmp_path / "r1.xlsx")
    t2 = {**TRUTH, "M444": "N"}                       # one real disagreement, on M444 only
    r2 = _reviewed(w2, k, tmp_path / "r2.xlsx", t2)

    _edit(r2, _sort_rows)
    app, msgs = _gui_load(tmp_path, monkeypatch, r1, r2, k, res)
    assert not [m for m in msgs if m[0] == "showerror"]
    ag = app.val["inter_rater"]
    assert [kk.upper() for kk in ag["disagreements"]] == ["M444"]
    assert {kk.upper(): (a, b) for kk, a, b in ag["per_unit"]}["M444"] == ("Positive", "Negative")


# ------------------------------------------------------------------ the real LabelsDialog (needs a display) ----
def _root():
    g = _gui()
    try:
        root = g.ctk.CTk()
    except Exception as e:                                  # noqa: BLE001 - no display
        pytest.skip(f"no display for a real window: {e}")
    root.withdraw()
    return g, root


@pytest.mark.parametrize("op,ok", [("sorted rows", True), ("id column only", False)])
def test_real_labels_dialog_path(tmp_path, monkeypatch, op, ok):
    g, root = _root()
    try:
        res, w, k = _pair(tmp_path)
        p = _reviewed(w, k, tmp_path / "r1.xlsx")
        if op == "id column only":
            _edit(p, _ids_only_sorted)
        else:
            _edit(p, _sort_rows)
        msgs = []
        app = _app(monkeypatch, res, msgs)
        monkeypatch.setattr(g.filedialog, "askopenfilename", lambda **kw: str(k))
        dlg = g.LabelsDialog(root, str(p), app._labels_loaded)
        root.update()
        assert dlg.id_col.get() == "Review ID"
        dlg._ok()
        errs = [m for m in msgs if m[0] == "showerror"]
        if ok:
            assert not errs
            got = {kk.upper(): ("P" if v else "N") for kk, v in app.labels1.items()}
            assert got == {kk: v for kk, v in TRUTH.items() if v != "I"}
        else:
            assert errs and "do not match" in errs[0][1] and app.labels1 == {"previous": True}
    finally:
        root.destroy()


# ------------------------------------------------------------------ LibreOffice Calc performs the operation ----
def _soffice():
    exe = shutil.which("soffice")
    import importlib.util
    if importlib.util.find_spec("uno") is None:
        exe = None
    if not exe:
        pytest.skip("LibreOffice with Python UNO not installed")
    return exe


@pytest.fixture(scope="module")
def calc():
    exe = _soffice()
    import uno  # noqa: F401  (pyuno must be imported before com.sun.star)
    prof = tempfile.mkdtemp(prefix="lo-prof-")
    port = 2099
    proc = subprocess.Popen([exe, "--headless", "--norestore", "--nologo", f"-env:UserInstallation=file://{prof}",
                             f"--accept=socket,host=127.0.0.1,port={port};urp;"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    ctx = None
    for _ in range(60):
        try:
            local = uno.getComponentContext()
            res = local.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", local)
            ctx = res.resolve(f"uno:socket,host=127.0.0.1,port={port};urp;StarOffice.ComponentContext")
            break
        except Exception:                                   # noqa: BLE001 - still starting
            time.sleep(0.5)
    if ctx is None:
        proc.kill()
        pytest.skip("LibreOffice did not start")
    desktop = ctx.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", ctx)
    yield desktop
    try:
        desktop.terminate()
    except Exception:                                       # noqa: BLE001
        pass
    proc.wait(timeout=20)
    shutil.rmtree(prof, ignore_errors=True)


def _calc_sort(desktop, path, cols, key=0):  # noqa: C901
    """Open the .xlsx in LibreOffice Calc, sort the given column span (e.g. 'B' or 'A:J') of the data rows by the
    span's column number `key`, descending, and save it again as .xlsx (Calc MS Excel 2007 XML)."""
    import uno
    from com.sun.star.beans import PropertyValue
    from com.sun.star.table import TableSortField

    def prop(n, v):
        p = PropertyValue()
        p.Name, p.Value = n, v
        return p
    url = uno.systemPathToFileUrl(str(path))
    doc = desktop.loadComponentFromURL(url, "_blank", 0, (prop("Hidden", True),))
    try:
        sh = doc.Sheets.getByName("Patient labels")
        last = 1 + len(PICKS)
        a, _, b = cols.partition(":")
        rng = sh.getCellRangeByName(f"{a}2:{b or a}{last}")
        f = TableSortField()
        f.Field, f.IsAscending = key, False
        desc = rng.createSortDescriptor()
        for d in desc:
            if d.Name == "SortFields":
                d.Value = uno.Any("[]com.sun.star.table.TableSortField", (f,))
        rng.sort(desc)
        doc.storeToURL(url, (prop("FilterName", "Calc MS Excel 2007 XML"), prop("Overwrite", True)))
    finally:
        doc.close(True)


def test_libreoffice_round_trip_keeps_row_checks(tmp_path, calc):
    _res, w, k = _pair(tmp_path)
    p = _reviewed(w, k, tmp_path / "reviewed.xlsx")
    import uno
    from com.sun.star.beans import PropertyValue
    pv = PropertyValue()
    pv.Name, pv.Value = "Hidden", True
    url = uno.systemPathToFileUrl(str(p))
    doc = calc.loadComponentFromURL(url, "_blank", 0, (pv,))
    f = PropertyValue()
    f.Name, f.Value = "FilterName", "Calc MS Excel 2007 XML"
    doc.storeToURL(url, (f,))
    doc.close(True)
    st, _ = _import(p, k)
    assert _as_truth(st) == TRUTH


def test_libreoffice_sorting_only_the_id_column_is_refused(tmp_path, calc):
    _res, w, k = _pair(tmp_path)
    p = _reviewed(w, k, tmp_path / "reviewed.xlsx")
    ws = load_workbook(p)["Patient labels"]
    col = "ABCDEFGHIJKLMNOP"[_cols(ws)[0]]
    _calc_sort(calc, p, col)
    with pytest.raises(KeyMismatchError, match="do not match"):
        _import(p, k)


def test_libreoffice_sorting_whole_rows_is_accepted(tmp_path, calc):
    _res, w, k = _pair(tmp_path)
    p = _reviewed(w, k, tmp_path / "reviewed.xlsx")
    ws = load_workbook(p)["Patient labels"]
    last = "ABCDEFGHIJKLMNOP"[ws.max_column - 1]
    _calc_sort(calc, p, f"A:{last}", key=_cols(ws)[0])     # every column, keyed on Review ID
    st, _ = _import(p, k)
    assert _as_truth(st) == TRUTH
