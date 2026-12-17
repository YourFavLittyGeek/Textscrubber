"""Phase 4 privacy: pseudonymisation is opt-in, consistent, keeps missing MRNs apart, key file separate."""
from openpyxl import load_workbook

from accio.deid import pseudonymize_results
from accio.engine import Profile, analyze
from accio.export import export

PROF = Profile.from_dict({"name": "t", "concepts": [{"name": "A", "weight": 3, "terms": ["alpha"]}]})


def _res(mrn, acc, text="alpha seen", src="s"):
    r = analyze(text, PROF)
    r.meta = {"MRN": mrn, "Accession": acc} if mrn else {"Accession": acc}
    r.report_id = mrn or src
    r.source = src
    return r


def _cells(path):
    wb = load_workbook(path, read_only=True)
    return {str(c) for ws in wb.worksheets for row in ws.iter_rows(values_only=True) for c in row if c is not None}


def test_codes_consistent_and_missing_stays_missing():
    rs = [_res("00123", "X1", src="a"), _res("123", "X2", src="b"), _res("", "X3", src="c")]
    out, _rem, key = pseudonymize_results(rs)
    assert out[0].meta["MRN"] == out[1].meta["MRN"] == "P000001"     # same patient (leading zeros)
    assert "MRN" not in out[2].meta
    assert rs[0].meta["MRN"] == "00123"                                # originals untouched
    assert {k["Code"] for k in key} == {"P000001", "A000001", "A000002", "A000003"}


def test_mrn_kept_by_default_and_privacy_rows(tmp_path):
    p = tmp_path / "out.xlsx"
    export([_res("M555", "ACC9")], PROF, p, followup=False)
    cells = _cells(p)
    assert "M555" in cells and "included" in cells
    assert not (tmp_path / "out - linkage key (keep separate).xlsx").exists()


def test_pseudonymized_export_has_no_mrn_and_separate_key(tmp_path):
    p = tmp_path / "out.xlsx"
    export([_res("M555", "ACC9"), _res("M556", "ACC10")], PROF, p, followup=False, pseudonymize=True)
    cells = _cells(p)
    assert not any("M555" in c or "ACC9" in c for c in cells)
    key = _cells(tmp_path / "out - linkage key (keep separate).xlsx")
    assert {"M555", "ACC9", "P000001"} <= key
