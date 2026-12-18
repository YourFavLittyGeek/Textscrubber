"""1.10: project format 2 (sections, migration, preservation, newer-format refusal, 1.9 protection, backups) and the
manual-correction overlay (never changes results; attributed; withdrawals). Synthetic data only."""
import gzip
import json

import pytest

from accio import corrections as C
from accio import project as P
from accio.engine import analyze
from test_profile_provenance_188 import BASE

TEXTS = [("M1", "R1", "Saccular aneurysm of the left MCA, 6 mm."), ("M2", "R2", "No aneurysm."),
         ("M3", "R3", "Possible aneurysm of the basilar tip, 3 mm.")]


def results():
    out = []
    for mrn, rid, t in TEXTS:
        r = analyze(t, BASE)
        r.report_id, r.source = rid, "in.xlsx"
        r.meta = {"MRN": mrn, "Report date": "2025-01-01"}
        out.append(r)
    return out


def raw(path):
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return json.load(fh)


# --------------------------------------------------------------------------- project format
def test_v1_project_is_migrated_in_memory(tmp_path):
    p = tmp_path / "old.accio"
    P.save_project(p, results(), BASE, {}, backup=False)
    d = raw(p)
    d.pop("format_version")
    d.pop("project_id")
    with gzip.open(p, "wt", encoding="utf-8") as fh:            # what 1.9 wrote: no format version, no sections
        json.dump(d, fh)
    got = P.load_project(p)
    assert got["format_version_read"] == 1 and got["format_version"] == P.FORMAT_VERSION
    assert all(got[k] == [] for k in P.SECTIONS) and got["project_id"]
    assert len(got["results"]) == 3


def test_unknown_sections_are_preserved(tmp_path):
    p = tmp_path / "x.accio"
    P.save_project(p, results(), BASE, {"future_section": {"a": 1}, "corrections": []}, backup=False)
    got = P.load_project(p)
    keep = P.preserved_sections(got)
    assert keep["future_section"] == {"a": 1} and "results" not in keep
    P.save_project(p, got["results"], BASE, keep, backup=False)
    assert raw(p)["future_section"] == {"a": 1}


def test_newer_format_is_refused_and_never_overwritten(tmp_path):
    p = tmp_path / "new.accio"
    with gzip.open(p, "wt", encoding="utf-8") as fh:
        json.dump({"format_version": 99, "results": [], "something": "new"}, fh)
    before = p.read_bytes()
    with pytest.raises(P.ProjectFormatError):
        P.load_project(p)
    with pytest.raises(P.ProjectFormatError):
        P.save_project(p, results(), BASE, {})
    assert p.read_bytes() == before


def test_v2_data_hidden_from_19_so_it_cannot_be_overwritten(tmp_path):
    p = tmp_path / "v2.accio"
    cor = [{"id": "c", "type": "correction"}]
    P.save_project(p, results(), BASE, {"corrections": cor}, backup=False)
    d = raw(p)
    assert d["results"] == [] and len(d["results_v2"]) == 3     # 1.9 reads "results": an empty project
    assert P.load_project(p)["corrections"] == cor and len(P.load_project(p)["results"]) == 3
    q = tmp_path / "plain.accio"
    P.save_project(q, results(), BASE, {}, backup=False)
    assert len(raw(q)["results"]) == 3 and "results_v2" not in raw(q)   # nothing 1.10-only: 1.9 can still open it


def test_save_makes_a_backup_and_keeps_five(tmp_path):
    p = tmp_path / "b.accio"
    for i in range(8):
        P.save_project(p, results(), BASE, {"n": i})
    backups = P.list_backups("b")
    assert len(backups) == P.BACKUPS_KEPT
    assert not list(tmp_path.glob("*.tmp"))


# --------------------------------------------------------------------------- corrections overlay
def test_correction_is_attributed_and_never_changes_results():
    res = results()
    snapshot = [(r.classification, r.score, dict(r.measures), dict(r.meta)) for r in res]
    idx = C.index_results(res)
    k = C.report_key(res[0])
    c = C.make_correction(idx, k, "Classification", "Unlikely", "Dr A", project_id="p1", profile=BASE,
                          reason="synthetic")
    assert c["original"] == res[0].classification and c["corrected"] == "Unlikely"
    assert c["reviewer"] == "Dr A" and c["reason"] == "synthetic" and c["project_id"] == "p1"
    assert c["profile_digest"] == C.profile_digest(BASE) and c["time"] and c["accio_version"]
    rows = C.corrected_rows(res, [c])
    row = next(r for r in rows if r["report_key"] == k)
    assert row["fields"]["Classification"] == {"original": res[0].classification, "corrected": "Unlikely"} or \
        (row["fields"]["Classification"]["original"] == res[0].classification
         and row["fields"]["Classification"]["corrected"] == "Unlikely")
    assert [(r.classification, r.score, dict(r.measures), dict(r.meta)) for r in res] == snapshot


@pytest.mark.parametrize("field,value,reviewer", [("Classification", "Maybe", "A"), ("Classification", None, "A"),
                                                  ("Nope", "x", "A"), ("Classification", "Unlikely", " ")])
def test_bad_corrections_are_refused(field, value, reviewer):
    res = results()
    idx = C.index_results(res)
    with pytest.raises(C.CorrectionError):
        C.make_correction(idx, C.report_key(res[0]), field, value, reviewer, project_id="p")


def test_correction_equal_to_original_is_refused():
    res = results()
    with pytest.raises(C.CorrectionError):
        C.make_correction(C.index_results(res), C.report_key(res[0]), "Classification", res[0].classification, "A",
                          project_id="p")


def test_withdrawal_keeps_history_and_latest_correction_wins():
    res = results()
    idx, k = C.index_results(res), C.report_key(res[0])
    c1 = C.make_correction(idx, k, "Classification", "Unlikely", "A", project_id="p")
    c2 = C.make_correction(idx, k, "Classification", "Possible", "B", project_id="p")
    c2["time"] = "9999-01-01T00:00:00+00:00"
    log = [c1, c2]
    assert C.effective(log)[(k, "Classification", "")]["corrected"] == "Possible"
    w = C.make_withdrawal(log, c2["id"], "B", "entered in error")
    log.append(w)
    assert C.effective(log)[(k, "Classification", "")]["corrected"] == "Unlikely"
    assert len(log) == 3 and w["withdraws"] == c2["id"] and w["reviewer"] == "B"
    with pytest.raises(C.CorrectionError):
        C.make_withdrawal(log, c2["id"], "B")                       # not twice
    with pytest.raises(C.CorrectionError):
        C.make_withdrawal(log, c1["id"], "")                       # attributed
