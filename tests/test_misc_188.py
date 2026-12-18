"""1.8.8 F11 (a locked file is named, with the right advice) and F14 (a new recorded random seed per draw).
Synthetic data only."""
import os

import pytest

from accio.export import ReviewExportLocked, export_review, key_path_for
from accio.research import read_design, review_sample
from test_integrity_186 import POL, _app, _gui, cohort, design_for

REAL = os.replace


def _locked_replace(name):
    def rep(src, dst):
        if os.path.basename(str(src)) == name:              # moving the user's existing file aside fails
            raise PermissionError(13, "The process cannot access the file", str(src))
        return REAL(src, dst)
    return rep


def test_locked_destination_is_named_and_nothing_changes(tmp_path, monkeypatch):
    res = cohort()
    s, d = design_for(res, ["a1", "b1"])
    w = tmp_path / "rev.xlsx"
    w.write_bytes(b"open in Excel")
    k = key_path_for(w)
    k.parent.mkdir(parents=True, exist_ok=True)
    k.write_bytes(b"old key")
    monkeypatch.setattr(os, "replace", _locked_replace("rev.xlsx"))
    with pytest.raises(ReviewExportLocked, match="“rev.xlsx” is open in another program") as e:
        export_review(s, w, d, res, POL, overwrite=True)
    assert "analysis" not in str(e.value)
    assert w.read_bytes() == b"open in Excel" and k.read_bytes() == b"old key"


def test_gui_locked_message(tmp_path, monkeypatch):
    g = _gui()
    msgs = []
    app = _app(monkeypatch, cohort(), msgs)
    w = tmp_path / "rev.xlsx"
    w.write_bytes(b"open in Excel")
    monkeypatch.setattr(g.filedialog, "asksaveasfilename", lambda **kw: str(w))
    monkeypatch.setattr(os, "replace", _locked_replace("rev.xlsx"))
    app.make_review_sample()
    err = [m for m in msgs if m[0] == "showerror"]
    assert err and "rev.xlsx" in err[0][1] and "Close the file" in err[0][1] and "Run the analysis" not in err[0][1]


def test_each_draw_has_its_own_recorded_seed(tmp_path, monkeypatch):
    g = _gui()
    seeds = []
    for i in range(2):
        msgs = []
        app = _app(monkeypatch, cohort(), msgs)
        monkeypatch.setattr(g.filedialog, "asksaveasfilename", lambda **kw: str(tmp_path / f"r{i}.xlsx"))
        app.make_review_sample()
        d = read_design(key_path_for(tmp_path / f"r{i}.xlsx"))
        seeds.append(int(d["Random seed"]))
        # the recorded seed reproduces the drawn sample exactly
        per = {"Likely": 50, "Possible": 50, "Unlikely": 100}
        again = review_sample(app.results, per, seed=seeds[-1], unit=d["Unit"], policy=POL)
        from accio.research import review_id
        assert sorted(review_id(r, d["Unit"]) for r in again) == sorted(d["sampled"])
    assert seeds[0] != seeds[1] and 2026 not in seeds
