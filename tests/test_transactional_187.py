"""1.8.7 M6: the reviewer workbook and its key file are published as one checked pair or not at all.
Synthetic data only. Failures are injected; nothing here touches real files outside tmp_path."""
import os

import openpyxl
import pytest
from openpyxl import load_workbook

from accio import export as ex
from accio.export import ReviewExportError, ReviewExportIncomplete, export_review, key_path_for
from test_integrity_186 import _app, _gui, cohort, design_for

POL = "exclude_confirmed"
REAL_SAVE = openpyxl.Workbook.save
REAL_REPLACE = os.replace


def _sample():
    res = cohort()
    s, d = design_for(res, ["a1", "b1", "n1"])
    return res, s, d


def _run(tmp_path, overwrite=False, name="rev.xlsx"):
    res, s, d = _sample()
    return export_review(s, tmp_path / name, d, res, POL, overwrite=overwrite)


def _left(tmp_path):
    """Everything in the folder (temporary export folders included)."""
    return sorted(p.name for p in tmp_path.iterdir())


def _save_failing(match, exc):
    def save(self, p):
        if os.path.basename(str(p)) == match:
            raise exc
        return REAL_SAVE(self, p)
    return save


def test_success_publishes_checked_pair_and_cleans_up(tmp_path):
    w, k = _run(tmp_path)
    assert _left(tmp_path) == sorted([w.name, k.name])            # no temporary folder left
    assert k == key_path_for(w)


@pytest.mark.parametrize("which,exc", [
    ("review.xlsx", OSError(13, "Permission denied")),
    ("key.xlsx", OSError(13, "Permission denied")),
    ("key.xlsx", OSError(28, "No space left on device")),
    ("review.xlsx", OSError(28, "No space left on device")),
])
def test_write_failure_publishes_nothing(tmp_path, monkeypatch, which, exc):
    monkeypatch.setattr(openpyxl.Workbook, "save", _save_failing(which, exc))
    with pytest.raises(ReviewExportError, match="nothing was published"):
        _run(tmp_path)
    assert _left(tmp_path) == []


def test_interrupted_export_publishes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(openpyxl.Workbook, "save", _save_failing("key.xlsx", KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        _run(tmp_path)
    assert _left(tmp_path) == []


@pytest.mark.parametrize("which,sheet,cell", [("review.xlsx", "About", "B2"), ("key.xlsx", "Crosswalk", "B2")])
def test_validation_failure_publishes_nothing(tmp_path, monkeypatch, which, sheet, cell):
    def corrupting(self, p):
        REAL_SAVE(self, p)
        if os.path.basename(str(p)) == which:                         # the file on disk differs from what was meant
            wb = load_workbook(p)
            wb[sheet][cell] = "CORRUPTED"
            REAL_SAVE(wb, p)
    monkeypatch.setattr(openpyxl.Workbook, "save", corrupting)
    with pytest.raises(ReviewExportError, match="did not check out as one pair"):
        _run(tmp_path)
    assert _left(tmp_path) == []


def test_unwritable_folder(tmp_path, monkeypatch):
    import tempfile

    def denied(*a, **k):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(tempfile, "mkdtemp", denied)
    with pytest.raises(ReviewExportError, match="Cannot write"):
        _run(tmp_path)
    assert _left(tmp_path) == []


@pytest.mark.parametrize("existing", ["workbook", "key", "both"])
def test_existing_files_never_overwritten_without_permission(tmp_path, existing):
    w, k = tmp_path / "rev.xlsx", key_path_for(tmp_path / "rev.xlsx")
    for f in ({"workbook": [w], "key": [k], "both": [w, k]}[existing]):
        f.write_bytes(b"USER DATA " + f.name.encode())
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    with pytest.raises(ReviewExportError, match="Not overwritten"):
        _run(tmp_path)
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before


def test_overwrite_only_when_authorised(tmp_path):
    w, k = tmp_path / "rev.xlsx", key_path_for(tmp_path / "rev.xlsx")
    w.write_bytes(b"old workbook")
    k.write_bytes(b"old key")
    _run(tmp_path, overwrite=True)
    assert w.read_bytes()[:2] == b"PK" and k.read_bytes()[:2] == b"PK"
    assert _left(tmp_path) == sorted([w.name, k.name])


def _replace_failing(dest_name, exc=OSError(5, "I/O error")):
    def rep(src, dst):
        if os.path.basename(str(dst)) == dest_name and os.path.basename(str(src)) in ("review.xlsx", "key.xlsx"):
            raise exc
        return REAL_REPLACE(src, dst)
    return rep


@pytest.mark.parametrize("fail_on", ["rev.xlsx", "rev - Accio key (do not share).xlsx"])
@pytest.mark.parametrize("pre_existing", [False, True])
def test_publish_failure_rolls_back_and_restores(tmp_path, monkeypatch, fail_on, pre_existing):
    w, k = tmp_path / "rev.xlsx", key_path_for(tmp_path / "rev.xlsx")
    if pre_existing:
        w.write_bytes(b"previous workbook")
        k.write_bytes(b"previous key")
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    monkeypatch.setattr(os, "replace", _replace_failing(fail_on))
    with pytest.raises(ReviewExportError, match="nothing was changed") as e:
        _run(tmp_path, overwrite=pre_existing)
    assert not isinstance(e.value, ReviewExportIncomplete)
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before      # exactly as before, temp gone


def test_unrecoverable_state_is_reported_and_previous_files_kept(tmp_path, monkeypatch):
    w, k = tmp_path / "rev.xlsx", key_path_for(tmp_path / "rev.xlsx")
    w.write_bytes(b"previous workbook")
    k.write_bytes(b"previous key")
    monkeypatch.setattr(os, "replace", _replace_failing(k.name))
    real_remove = os.remove

    def stuck(p):                                                  # the new workbook cannot be removed
        if os.path.basename(str(p)) == w.name:
            raise PermissionError(13, "locked")
        return real_remove(p)
    monkeypatch.setattr(os, "remove", stuck)
    with pytest.raises(ReviewExportIncomplete, match="Do NOT give either file") as e:
        _run(tmp_path, overwrite=True)
    msg = str(e.value)
    assert "rev.xlsx" in msg
    rec = [p for p in tmp_path.iterdir() if p.is_dir()]
    assert len(rec) == 1 and rec[0].name in msg                    # the recovery folder is named
    assert (rec[0] / "previous-rev.xlsx").read_bytes() == b"previous workbook"   # user's file preserved
    assert k.read_bytes() == b"previous key"                       # the key was restored


# ---- GUI: confirmation and no false success --------------------------------------------------------------
def test_gui_asks_before_replacing_and_keeps_files_on_no(tmp_path, monkeypatch):
    g = _gui()
    res = cohort()
    msgs = []
    app = _app(monkeypatch, res, msgs)
    w, k = tmp_path / "rev.xlsx", key_path_for(tmp_path / "rev.xlsx")
    k.write_bytes(b"key for a workbook already sent out")
    monkeypatch.setattr(g.filedialog, "asksaveasfilename", lambda **kw: str(w))
    monkeypatch.setattr(g.messagebox, "askyesno",            # yes to the privacy review, NO to replacing
                        lambda *a, **kw: "Privacy review" in a[1] or msgs.append(("ask", a[1])) or False)
    app.make_review_sample()
    assert [m[0] for m in msgs] == ["ask"] and k.read_bytes() == b"key for a workbook already sent out"
    assert not w.exists()
    msgs.clear()
    monkeypatch.setattr(g.messagebox, "askyesno", lambda *a, **kw: True)
    app.make_review_sample()
    assert [m[0] for m in msgs] == ["showinfo", "open"] and k.read_bytes()[:2] == b"PK"


def test_gui_write_failure_shows_error_not_success(tmp_path, monkeypatch):
    g = _gui()
    msgs = []
    app = _app(monkeypatch, cohort(), msgs)
    monkeypatch.setattr(g.filedialog, "asksaveasfilename", lambda **kw: str(tmp_path / "rev.xlsx"))
    monkeypatch.setattr(openpyxl.Workbook, "save", _save_failing("key.xlsx", OSError(28, "No space left")))
    app.make_review_sample()
    assert [m[0] for m in msgs] == ["showerror"] and "NOT created" in msgs[0][1]
    assert _left(tmp_path) == []


def test_gui_incomplete_state_message(tmp_path, monkeypatch):
    g = _gui()
    msgs = []
    app = _app(monkeypatch, cohort(), msgs)
    monkeypatch.setattr(g.filedialog, "asksaveasfilename", lambda **kw: str(tmp_path / "rev.xlsx"))

    def boom(*a, **k):
        raise ReviewExportIncomplete("Export failed and could not be fully undone. Do NOT give either file …")
    monkeypatch.setattr(g, "export_review", boom)
    app.make_review_sample()
    assert [m[0] for m in msgs] == ["showerror"] and "did NOT complete" in msgs[0][1]


def test_module_has_no_unchecked_second_writer():
    import inspect
    src = inspect.getsource(ex.export_review)
    assert ".save(" not in src                                     # only _write_review_pair writes files
