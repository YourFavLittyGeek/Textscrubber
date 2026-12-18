"""1.8.8 F6: a coded Accio reviewer workbook accepts only 1, 0 or I. Words such as 'none', '-', 'control' or
'likely' are never guessed as Negative/Positive. Legacy label files may use words only after the user confirms
exactly how each word is read. Synthetic data only."""
import csv

import pytest
from openpyxl import load_workbook

from accio.research import collect_label_states, label_vocabulary, read_design, strict_label
from test_integrity_186 import _app, _gui, cohort
from test_row_integrity_188 import _cols, _pair, _reviewed

AMBIGUOUS = ["none", "-", "control", "likely", "yes", "no", "Positive", "absent", "+", "unclear", "maybe"]


@pytest.mark.parametrize("word", AMBIGUOUS)
def test_strict_mode_never_guesses(word):
    s = collect_label_states([("RV-1", word)], strict=True)
    assert s["labels"] == {} and s["indeterminate"] == set() and s["unrecognised"] == {"RV-1"}


@pytest.mark.parametrize("raw,state", [("1", True), ("0", False), (" 1 ", True), ("I", "I"), ("i", "I")])
def test_strict_mode_accepts_only_1_0_i(raw, state):
    assert strict_label(raw) == state
    s = collect_label_states([("RV-1", raw)], strict=True)
    if state == "I":
        assert s["indeterminate"] == {"RV-1"}
    else:
        assert s["labels"] == {"RV-1": state}


def test_legacy_mode_unchanged_but_vocabulary_reported():
    s = collect_label_states([("M1", "none"), ("M2", "likely"), ("M3", "1")])
    assert s["labels"] == {"M1": False, "M2": True, "M3": True}       # legacy behaviour kept ...
    voc = label_vocabulary(["none", "likely", "1", "0", "I", "none", "maybe"])
    assert voc == {("none", "Negative"): 2, ("likely", "Positive"): 1,
                   ("maybe", "Not recognised (left out)"): 1}           # ... but listed for confirmation


def _root():
    g = _gui()
    try:
        root = g.ctk.CTk()
    except Exception as e:                                  # noqa: BLE001 - no display
        pytest.skip(f"no display for a real window: {e}")
    root.withdraw()
    return g, root


def test_real_dialog_coded_workbook_reads_words_as_unrecognised(tmp_path, monkeypatch):
    g, root = _root()
    try:
        res, w, k = _pair(tmp_path)
        p = _reviewed(w, k, tmp_path / "r1.xlsx")
        cw = read_design(k)["crosswalk"]
        wb = load_workbook(p)
        ws = wb["Patient labels"]
        ii, li, _ni, _ti = _cols(ws)
        for row in ws.iter_rows(min_row=2):                  # M222 (truly N) answered 'none', M111 'likely'
            internal = cw[row[ii].value.upper()].upper()
            if internal == "M222":
                row[li].value = "none"
            if internal == "M111":
                row[li].value = "likely"
        wb.save(p)
        msgs = []
        app = _app(monkeypatch, res, msgs)
        monkeypatch.setattr(g.filedialog, "askopenfilename", lambda **kw: str(k))
        asked = []
        monkeypatch.setattr(g.messagebox, "askyesno", lambda *a, **kw: asked.append(a) or True)
        dlg = g.LabelsDialog(root, str(p), app._labels_loaded)
        root.update()
        assert dlg.strict
        dlg._ok()
        assert not asked                                       # no word mapping offered for a coded workbook
        got = {kk.upper(): v for kk, v in app.labels1.items()}
        assert "M222" not in got and "M111" not in got         # never read as Negative / Positive
        assert {x.upper() for x in app.rater1["states"]["unrecognised"]} == {"M111", "M222"}
    finally:
        root.destroy()


@pytest.mark.parametrize("answer", [False, True])
def test_real_dialog_legacy_words_need_confirmation(tmp_path, monkeypatch, answer):
    g, root = _root()
    try:
        p = tmp_path / "labels.csv"
        with open(p, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows([["MRN", "Label"], ["M111", "1"], ["M222", "none"], ["M444", "likely"]])
        msgs = []
        app = _app(monkeypatch, cohort(), msgs)
        asked = []
        monkeypatch.setattr(g.messagebox, "askyesno", lambda *a, **kw: asked.append(a[1]) or answer)
        done = []
        dlg = g.LabelsDialog(root, str(p), lambda *a, **kw: done.append(a))
        root.update()
        dlg.id_col.set("MRN")
        dlg.lab_col.set("Label")
        dlg._ok()
        assert asked and "“none” → Negative" in asked[0] and "“likely” → Positive" in asked[0]
        assert bool(done) is answer                            # nothing loaded unless confirmed
    finally:
        try:
            root.destroy()
        except Exception:                                      # noqa: BLE001 - dialog already destroyed it
            pass
