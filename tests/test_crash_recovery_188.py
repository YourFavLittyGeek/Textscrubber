"""1.8.8 F5: a review export killed at any stage (hard process exit, no Python clean-up) never leaves report text,
MRNs or the old key beside the reviewer's files, never loses the user's previous files, and is offered for
recovery at the next start. Synthetic data only; each crash runs in a child process."""
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from accio import transact
from accio.export import key_path_for, verify_published_pair

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

CHILD = textwrap.dedent("""
    import os, sys
    sys.path[:0] = [{root!r}, {tests!r}]
    from accio import transact
    from accio.export import export_review
    from test_integrity_186 import cohort, design_for
    target = {target!r}
    real_set = transact.Transaction.set_state
    def set_state(self, state, **kw):
        real_set(self, state, **kw)
        if state == target:
            os._exit(70)                       # like a power cut: no finally blocks, no rollback
    transact.Transaction.set_state = set_state
    if target == "mid-publish-key":            # killed between copying the key's .part file and renaming it
        real_replace = os.replace
        def rep(src, dst):
            if str(src).endswith("-key.part"):
                os._exit(70)
            return real_replace(src, dst)
        transact.os.replace = rep
    res = cohort()
    s, d = design_for(res, ["a1", "b1", "n1"])
    export_review(s, {dest!r}, d, res, "exclude_confirmed", overwrite={overwrite!r})
    os._exit(0)
""")

STAGES = ["prepared", "generated", "validated", "originals-preserved", "published-workbook", "mid-publish-key",
          "published-key", "verified"]


def _crash(tmp_path, target, overwrite):
    dest = tmp_path / "out" / "rev.xlsx"
    code = CHILD.format(root=str(ROOT), tests=str(HERE), target=target, dest=str(dest), overwrite=overwrite)
    p = subprocess.run([sys.executable, "-c", code], env=os.environ.copy(), capture_output=True, text=True,
                       timeout=120)
    return dest, p


def _prepare(tmp_path, previous):
    dest = tmp_path / "out" / "rev.xlsx"
    dest.parent.mkdir(parents=True)
    k = key_path_for(dest)
    k.parent.mkdir(parents=True, exist_ok=True)
    if previous:
        dest.write_bytes(b"PREVIOUS WORKBOOK")
        k.write_bytes(b"PREVIOUS KEY (old MRN crosswalk)")
    return dest, k


@pytest.mark.parametrize("previous", [False, True])
@pytest.mark.parametrize("stage", STAGES)
def test_crash_at_each_stage_then_restore(tmp_path, stage, previous):
    dest, k = _prepare(tmp_path, previous)
    _, p = _crash(tmp_path, stage, previous)
    assert p.returncode == 70, p.stderr
    # 1. nothing sensitive beside the reviewer's files: only final names, never temp folders or keys
    beside = sorted(x.name for x in dest.parent.iterdir())
    assert all(x == "rev.xlsx" or (x.startswith("~accio-") and x.endswith("-workbook.part")) for x in beside), beside
    # 2. the previous files are never lost: either still in place or kept in the protected transaction folder
    items = transact.list_incomplete()
    assert len(items) == 1
    it = items[0]
    rec = Path(it["recovery_dir"])
    assert str(rec).startswith(str(transact.data_root()))
    if previous:
        wb_ok = (dest.exists() and dest.read_bytes() == b"PREVIOUS WORKBOOK") or \
            (rec / "previous-workbook.xlsx").read_bytes() == b"PREVIOUS WORKBOOK"
        key_ok = (k.exists() and k.read_bytes() == b"PREVIOUS KEY (old MRN crosswalk)") or \
            (rec / "previous-key.xlsx").read_bytes() == b"PREVIOUS KEY (old MRN crosswalk)"
        assert wb_ok and key_ok
    # 3. the journal holds no patient identifiers
    journal = (rec / "journal.json").read_text(encoding="utf-8")
    for ident in ("M111", "A100", "MRN", "aneurysm"):
        assert ident not in journal
    json.loads(journal)
    # 4. restore puts everything back exactly and removes the transaction folder
    r = transact.recover(it["txid"], "restore")
    assert r["ok"], r
    assert transact.list_incomplete() == [] and not rec.exists()
    assert sorted(x.name for x in dest.parent.iterdir()) == (["rev.xlsx"] if previous else [])
    if previous:
        assert dest.read_bytes() == b"PREVIOUS WORKBOOK"
        assert k.read_bytes() == b"PREVIOUS KEY (old MRN crosswalk)"
    else:
        assert not k.exists()


@pytest.mark.parametrize("previous", [False, True])
def test_crash_after_both_published_can_keep_new_pair(tmp_path, previous):
    dest, k = _prepare(tmp_path, previous)
    _, p = _crash(tmp_path, "published-key", previous)
    assert p.returncode == 70, p.stderr
    it = transact.list_incomplete()[0]
    assert it["all_new_published"]
    r = transact.recover(it["txid"], "keep", verify=verify_published_pair)
    assert r["ok"], r
    assert dest.read_bytes()[:2] == b"PK" and k.read_bytes()[:2] == b"PK"
    verify_published_pair({"workbook": str(dest), "key": str(k)})
    if previous:
        kept = Path(r["previous_dir"])
        assert (kept / dest.name).read_bytes() == b"PREVIOUS WORKBOOK"
    assert transact.list_incomplete() == []


def test_keep_refused_when_only_one_file_published(tmp_path):
    dest, k = _prepare(tmp_path, True)
    _crash(tmp_path, "published-workbook", True)
    it = transact.list_incomplete()[0]
    assert not it["all_new_published"]
    r = transact.recover(it["txid"], "keep", verify=verify_published_pair)
    assert not r["ok"]
    assert transact.list_incomplete()                       # still offered; nothing deleted


def test_restore_never_deletes_a_file_someone_else_changed(tmp_path):
    dest, k = _prepare(tmp_path, True)
    _crash(tmp_path, "published-key", True)
    dest.write_bytes(b"EDITED BY THE USER AFTER THE CRASH")
    it = transact.list_incomplete()[0]
    r = transact.recover(it["txid"], "restore")
    assert not r["ok"] and "changed by someone else" in r["problems"][0]
    assert dest.read_bytes() == b"EDITED BY THE USER AFTER THE CRASH"
    rec = Path(it["recovery_dir"])
    assert (rec / "previous-workbook.xlsx").read_bytes() == b"PREVIOUS WORKBOOK"   # still kept


def test_cleanup_failure_is_reported_not_ignored(tmp_path, monkeypatch):
    import shutil
    from test_integrity_186 import cohort, design_for
    from accio.export import export_review
    real = shutil.rmtree

    def stuck(p, *a, **kw):
        if "transactions" in str(p):
            raise PermissionError(13, "locked by antivirus")
        return real(p, *a, **kw)
    monkeypatch.setattr(shutil, "rmtree", stuck)
    res = cohort()
    s, d = design_for(res, ["a1", "b1", "n1"])
    out = export_review(s, tmp_path / "rev.xlsx", d, res, "exclude_confirmed")
    assert out.cleanup_error and "locked by antivirus" in out.cleanup_error and "MRN" in out.cleanup_error


def test_key_location_warnings():
    w = transact.key_location_warnings
    assert w("/home/u/Documents/Accio/keys/k.xlsx", "/home/u/Desktop/rev.xlsx") == []
    assert any("SAME folder" in x for x in w("/home/u/Desktop/k.xlsx", "/home/u/Desktop/rev.xlsx"))
    assert any("cloud" in x for x in w("/home/u/OneDrive - Hospital/keys/k.xlsx"))
    assert any("cloud" in x for x in w("/home/u/Dropbox/k.xlsx"))
    assert any("cloud" in x for x in w("/home/u/Google Drive/k.xlsx"))


def test_gui_startup_offers_recovery_and_restores_only_on_request(tmp_path, monkeypatch):
    from test_integrity_186 import _gui
    g = _gui()
    dest, k = _prepare(tmp_path, True)
    _crash(tmp_path, "published-workbook", True)
    app = g.AccioApp.__new__(g.AccioApp)
    asked, shown = [], []
    monkeypatch.setattr(g.messagebox, "askyesnocancel", lambda *a, **kw: asked.append(a[1]) or None)
    monkeypatch.setattr(g.messagebox, "showinfo", lambda *a, **kw: shown.append(a[1]))
    app.check_interrupted_exports()                      # Cancel = decide later: nothing touched
    assert len(asked) == 1 and "rev.xlsx" in asked[0] and "MRNs" in asked[0]
    assert transact.list_incomplete()
    monkeypatch.setattr(g.messagebox, "askyesnocancel", lambda *a, **kw: True)
    app.check_interrupted_exports()                      # Yes = restore
    assert dest.read_bytes() == b"PREVIOUS WORKBOOK" and k.read_bytes().startswith(b"PREVIOUS KEY")
    assert transact.list_incomplete() == [] and shown
