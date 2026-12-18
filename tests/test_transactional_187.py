"""1.8.7 M6: the reviewer workbook and its key file are published as one checked pair or not at all.
1.8.8 (F5): the key goes to the separate keys folder and temporary/recovery files live in Accio's protected
area, so every check below looks at the destination folder, the keys folder AND the transaction area.
Synthetic data only. Failures are injected; nothing here touches real files outside pytest's tmp folders."""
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
    """Everything in the destination folder, the keys folder and Accio's transaction area."""
    from accio.transact import data_root, default_keys_dir
    out = [p.name for p in tmp_path.iterdir()]
    for d in (default_keys_dir(), data_root() / "transactions"):
        if d.exists():
            out += [p.name for p in d.iterdir()]
    return sorted(out)


def _snapshot(tmp_path):
    from accio.transact import default_keys_dir
    snap = {p.name: p.read_bytes() for p in tmp_path.iterdir() if p.is_file()}
    if default_keys_dir().exists():
        snap.update({"KEYS/" + p.name: p.read_bytes() for p in default_keys_dir().iterdir()})
    return snap


def _key(w):
    k = key_path_for(w)
    k.parent.mkdir(parents=True, exist_ok=True)
    return k


def _save_failing(match, exc):
    def save(self, p):
        if os.path.basename(str(p)) == match:
            raise exc
        return REAL_SAVE(self, p)
    return save


def test_success_publishes_checked_pair_and_cleans_up(tmp_path):
    w, k = _run(tmp_path)
    assert _left(tmp_path) == sorted([w.name, k.name])            # no temporary folder left anywhere
    assert k == key_path_for(w) and k.parent != w.parent           # key kept apart from the workbook (Q3)


@pytest.mark.parametrize("which,exc", [
    ("new-workbook.xlsx", OSError(13, "Permission denied")),
    ("new-key.xlsx", OSError(13, "Permission denied")),
    ("new-key.xlsx", OSError(28, "No space left on device")),
    ("new-workbook.xlsx", OSError(28, "No space left on device")),
])
def test_write_failure_publishes_nothing(tmp_path, monkeypatch, which, exc):
    monkeypatch.setattr(openpyxl.Workbook, "save", _save_failing(which, exc))
    with pytest.raises(ReviewExportError, match="nothing was published"):
        _run(tmp_path)
    assert _left(tmp_path) == []


def test_interrupted_export_publishes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(openpyxl.Workbook, "save", _save_failing("new-key.xlsx", KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        _run(tmp_path)
    assert _left(tmp_path) == []


@pytest.mark.parametrize("which,sheet,cell", [("new-workbook.xlsx", "About", "B2"), ("new-key.xlsx", "Crosswalk", "B2")])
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
    from accio import transact

    def denied(*a, **k):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(transact, "transactions_dir", denied)
    with pytest.raises(ReviewExportError, match="Cannot prepare"):
        _run(tmp_path)
    assert _left(tmp_path) == []


@pytest.mark.parametrize("existing", ["workbook", "key", "both"])
def test_existing_files_never_overwritten_without_permission(tmp_path, existing):
    w, k = tmp_path / "rev.xlsx", _key(tmp_path / "rev.xlsx")
    for f in ({"workbook": [w], "key": [k], "both": [w, k]}[existing]):
        f.write_bytes(b"USER DATA " + f.name.encode())
    before = _snapshot(tmp_path)
    with pytest.raises(ReviewExportError, match="Not overwritten"):
        _run(tmp_path)
    assert _snapshot(tmp_path) == before


def test_overwrite_only_when_authorised(tmp_path):
    w, k = tmp_path / "rev.xlsx", _key(tmp_path / "rev.xlsx")
    w.write_bytes(b"old workbook")
    k.write_bytes(b"old key")
    r = _run(tmp_path, overwrite=True)
    assert w.read_bytes()[:2] == b"PK" and k.read_bytes()[:2] == b"PK"
    assert _left(tmp_path) == sorted([w.name, k.name])
    from pathlib import Path                                       # 1.8.8: replaced files are kept, not deleted
    kept = Path(r.previous_dir)
    assert (kept / w.name).read_bytes() == b"old workbook" and (kept / k.name).read_bytes() == b"old key"
    assert r.cleanup_error is None


def _replace_failing(dest_name, exc=OSError(5, "I/O error")):
    def rep(src, dst):
        if os.path.basename(str(dst)) == dest_name and str(src).endswith(".part"):
            raise exc
        return REAL_REPLACE(src, dst)
    return rep


@pytest.mark.parametrize("fail_on", ["rev.xlsx", "rev - Accio key (do not share).xlsx"])
@pytest.mark.parametrize("pre_existing", [False, True])
def test_publish_failure_rolls_back_and_restores(tmp_path, monkeypatch, fail_on, pre_existing):
    w, k = tmp_path / "rev.xlsx", _key(tmp_path / "rev.xlsx")
    if pre_existing:
        w.write_bytes(b"previous workbook")
        k.write_bytes(b"previous key")
    before = _snapshot(tmp_path)
    monkeypatch.setattr(os, "replace", _replace_failing(fail_on))
    with pytest.raises(ReviewExportError, match="nothing was changed") as e:
        _run(tmp_path, overwrite=pre_existing)
    assert not isinstance(e.value, ReviewExportIncomplete)
    assert _snapshot(tmp_path) == before                           # exactly as before
    assert _left(tmp_path) == sorted(n.split("/")[-1] for n in before)  # no temporary or .part file anywhere


def test_unrecoverable_state_is_reported_and_previous_files_kept(tmp_path, monkeypatch):
    w, k = tmp_path / "rev.xlsx", _key(tmp_path / "rev.xlsx")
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
    from accio.transact import data_root, list_incomplete
    rec = list((data_root() / "transactions").iterdir())
    assert len(rec) == 1 and str(rec[0]) in msg                    # the recovery folder is named
    assert not [p for p in tmp_path.iterdir() if p.is_dir()]       # nothing left beside the reviewer's files
    assert (rec[0] / "previous-workbook.xlsx").read_bytes() == b"previous workbook"   # user's file preserved
    assert k.read_bytes() == b"previous key"                       # the key was restored
    assert [i["txid"] for i in list_incomplete()] == [rec[0].name]  # offered for recovery at the next start


# ---- GUI: confirmation and no false success --------------------------------------------------------------
def test_gui_asks_before_replacing_and_keeps_files_on_no(tmp_path, monkeypatch):
    g = _gui()
    res = cohort()
    msgs = []
    app = _app(monkeypatch, res, msgs)
    w, k = tmp_path / "rev.xlsx", _key(tmp_path / "rev.xlsx")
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
    monkeypatch.setattr(openpyxl.Workbook, "save", _save_failing("new-key.xlsx", OSError(28, "No space left")))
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
    monkeypatch.setattr(g.services, "export_review", boom)
    app.make_review_sample()
    assert [m[0] for m in msgs] == ["showerror"] and "did NOT complete" in msgs[0][1]


def test_module_has_no_unchecked_second_writer():
    import inspect
    src = inspect.getsource(ex.export_review)
    assert ".save(" not in src                                     # only _write_review_pair writes files
