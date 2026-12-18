"""1.8.8 F7 (Q6): redaction ON by default and a mandatory passage-level privacy review before any reviewer
workbook is written. Every flagged passage is redacted, edited, or kept with a reason; the decisions are recorded
in the key file. Synthetic text only; nothing here certifies de-identification."""
import pytest
from openpyxl import load_workbook

from accio.export import ReviewExportError, export_review, review_privacy_items
from accio.research import sampling_design
from test_integrity_186 import _app, _gui
from test_privacy_review_187 import POL, _cohort


def _setup(deid=True):
    res = _cohort()
    by = {r.source: r for r in res}
    s = [by["a1"], by["b1"]]
    d = sampling_design(res, s, {"Likely": 1, "Unlikely": 1}, 1, "patient", POL)
    return res, s, d, review_privacy_items(s, res, POL, "patient", deid)


def _left(tmp_path):
    from accio.transact import data_root, default_keys_dir
    out = [p.name for p in tmp_path.iterdir()]
    for d in (default_keys_dir(), data_root() / "transactions"):
        if d.exists():
            out += [p.name for p in d.iterdir()]
    return out


def test_export_refused_without_review_and_nothing_written(tmp_path):
    res, s, d, items = _setup(deid=False)
    assert items                                                   # the synthetic text has flagged passages
    with pytest.raises(ReviewExportError, match="privacy review is required"):
        export_review(s, tmp_path / "rev.xlsx", d, res, POL, deid=False)
    assert _left(tmp_path) == []


@pytest.mark.parametrize("bad,match", [
    ("missing", "no decision"), ("keep without reason", "without a reason"), ("edit to empty", "empty text"),
    ("stale", "no longer in the text"), ("unknown action", "no decision")])
def test_incomplete_review_refused(tmp_path, bad, match):
    res, s, d, items = _setup(deid=False)
    dec = {i["key"]: {"action": "redact"} for i in items}
    k0 = items[0]["key"]
    if bad == "missing":
        dec.pop(k0)
    elif bad == "keep without reason":
        dec[k0] = {"action": "keep", "reason": "  "}
    elif bad == "edit to empty":
        dec[k0] = {"action": "edit", "text": ""}
    elif bad == "stale":
        dec["x|1|2|date"] = {"action": "redact"}
    else:
        dec[k0] = {"action": "ignore"}
    with pytest.raises(ReviewExportError, match=match):
        export_review(s, tmp_path / "rev.xlsx", d, res, POL, deid=False,
                      privacy_review={"decisions": dec, "acknowledged_by": "t"})
    assert _left(tmp_path) == []


def test_decisions_applied_and_recorded(tmp_path):
    res, s, d, items = _setup(deid=False)
    phone = next(i for i in items if i["passage"] == "555 222 3333")
    name = next(i for i in items if i["category"] == "possible name" and "Mary" in i["passage"])
    dec = {i["key"]: {"action": "redact"} for i in items}
    dec[name["key"]] = {"action": "edit", "text": "the patient"}
    keep = next(i for i in items if i["category"] == "date")         # a date kept for the chronology
    dec[keep["key"]] = {"action": "keep", "reason": "needed for the chronology"}
    w, k = export_review(s, tmp_path / "rev.xlsx", d, res, POL, deid=False,
                         privacy_review={"decisions": dec, "acknowledged_by": "Dr Reviewer"})
    text = " ".join(str(c) for r in load_workbook(w)["Reports"].iter_rows(min_row=2, values_only=True)
                    for c in r if c is not None)
    assert "555 222 3333" not in text and "[REDACTED]" in text
    assert "the patient" in text and keep["passage"] in text
    rows = list(load_workbook(k)["Privacy review"].iter_rows(values_only=True))
    meta = {r[0]: r[1] for r in rows if r and r[0]}
    assert meta["Privacy review completed"].startswith("yes") and meta["Reviewed by"] == "Dr Reviewer"
    assert meta["Redaction ruleset"].startswith("1.8.8") and meta["Passages flagged"] == len(items)
    i = next(n for n, r in enumerate(rows) if r and r[0] == "Review ID / Report ID shown")
    table = rows[i + 1:]
    assert len(table) == len(items) and all(str(r[0]).startswith("RV-") for r in table)
    assert {r[3] for r in table} == {"redact", "edit", "keep"}
    assert any(r[3] == "keep" and r[5] == "needed for the chronology" for r in table)
    assert any(r[3] == "edit" and r[4] == "the patient" for r in table)
    assert "Privacy review" not in load_workbook(w).sheetnames      # decisions never go to the reviewer


def test_redaction_on_by_default(tmp_path):
    res, s, d, items = _setup(deid=True)
    w, _k = export_review(s, tmp_path / "rev.xlsx", d, res, POL,
                          privacy_review={"decisions": {i["key"]: {"action": "redact"} for i in items},
                                          "acknowledged_by": "t"})
    text = " ".join(str(c) for r in load_workbook(w)["Reports"].iter_rows(min_row=2, values_only=True)
                    for c in r if c is not None)
    for g in ("Mary", "Major", "55501", "555 222 3333"):
        assert g not in text


def test_gui_cancel_in_privacy_review_writes_nothing(tmp_path, monkeypatch):
    g = _gui()
    msgs = []
    app = _app(monkeypatch, _cohort(), msgs)
    monkeypatch.setattr(g, "run_options", lambda: {"review_deid": False})
    monkeypatch.setattr(g.filedialog, "asksaveasfilename", lambda **kw: str(tmp_path / "rev.xlsx"))
    seen = []
    monkeypatch.setattr(g.AccioApp, "privacy_review", lambda self, items: seen.append(items) or None)
    app.make_review_sample()
    assert seen and seen[0] and _left(tmp_path) == [] and not [m for m in msgs if m[0] == "showinfo"]


def _root():
    g = _gui()
    try:
        root = g.ctk.CTk()
    except Exception as e:                                  # noqa: BLE001 - no display
        pytest.skip(f"no display for a real window: {e}")
    root.withdraw()
    return g, root


def test_real_privacy_dialog_requires_every_decision(tmp_path):
    g, root = _root()
    try:
        _res, _s, _d, items = _setup(deid=False)
        dlg = g.PrivacyReviewDialog(root, items)
        root.update()
        with pytest.raises(ValueError, match="still need a decision"):
            dlg.decisions()
        dlg.rows[0][1].set("Keep")                          # Keep without a reason: still incomplete
        dlg.redact_rest()
        with pytest.raises(ValueError, match="still need a decision"):
            dlg.decisions()
        dlg.rows[0][2].insert(0, "needed")
        with pytest.raises(ValueError, match="who reviewed"):
            dlg.decisions()
        dlg.who.insert(0, "SR")
        out = dlg.decisions()
        assert out["acknowledged_by"] == "SR" and len(out["decisions"]) == len(items)
        assert out["decisions"][items[0]["key"]] == {"action": "keep", "reason": "needed"}
        assert all(v == {"action": "redact"} for k, v in out["decisions"].items() if k != items[0]["key"])
        dlg._ok()
        assert dlg.result == out
    finally:
        root.destroy()
