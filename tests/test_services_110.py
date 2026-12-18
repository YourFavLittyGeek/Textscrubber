"""1.10 Phase 1: accio.services is the GUI-free orchestration layer. These tests drive it with no window and no
GUI toolkit, and check that every research guard still refuses through it (typed errors, nothing changed).
Synthetic data only; engineering checks, not clinical validation."""
import os
import subprocess
import sys
from pathlib import Path

import openpyxl
import pytest

from accio import services as S
from accio.engine import Profile, analyze
from accio.export import ReviewExportError, export_review, reviewer_paths
from accio.reference import REF_ADJ, REF_AGREED, REF_R1, REF_SINGLE
from accio.research import DESIGN_ACCIO, REVIEW_ID, read_design, sha256_file
from test_agreement_187 import _fill, _read
from test_integrity_186 import POL, cohort, design_for
from test_profile_provenance_188 import BASE, _cohort, _labels, _learned

PICKS = ["a1", "b1", "c1", "e1", "n1"]
OPTS = {"dups": "Mark", "policy": POL, "followup": True, "stable_pct": 10.0, "deid": False, "pseudo": False}
MAP = {"MRN": "MRN", "Report text": "Report", "Report date": "Date"}


# --------------------------------------------------------------------------- import isolation
def test_importing_services_does_not_load_the_gui_toolkit():
    code = ("import sys, accio.services\n"
            "bad = [m for m in ('tkinter', '_tkinter', 'customtkinter', 'accio.gui') if m in sys.modules]\n"
            "print(','.join(bad))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         cwd=Path(__file__).resolve().parents[1], check=True)
    assert out.stdout.strip() == "", out.stdout


def test_error_types_share_one_base():
    for cls in (S.InputError, S.IntegrityError, S.RefusedError, S.FileLockedError, S.OperationFailedError,
                S.IncompleteError):
        assert issubclass(cls, S.ServiceError)


# --------------------------------------------------------------------------- analysis
def _sheet(path, rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["MRN", "Report", "Date"])
    for r in rows:
        ws.append(list(r))
    wb.save(path)
    return path


def test_run_analysis_writes_results(tmp_path):
    src = _sheet(tmp_path / "in.xlsx", [("M1", "Saccular aneurysm of the left MCA, 6 mm.", "2025-01-01"),
                                        ("M2", "No aneurysm. Normal vessels.", "2025-02-01"),
                                        ("M3", "Possible aneurysm.", "2025-03-01")])
    stages = []
    r = S.run_analysis(BASE, str(src), True, MAP, None, str(tmp_path / "out.xlsx"), False, OPTS, stage=stages.append)
    assert len(r.results) == 3 and (tmp_path / "out.xlsx").exists()
    assert r.run_info["Input SHA-256"] == sha256_file(src)
    assert r.run_info["Duplicate policy (research analyses)"] == POL and stages
    assert [x.classification for x in r.results] == [analyze(t, BASE).classification for t in
                                                     ("Saccular aneurysm of the left MCA, 6 mm.",
                                                      "No aneurysm. Normal vessels.", "Possible aneurysm.")]


def test_run_analysis_with_no_reports_is_input_error(tmp_path):
    src = _sheet(tmp_path / "empty.xlsx", [])
    with pytest.raises(S.InputError, match="No reports"):
        S.run_analysis(BASE, str(src), True, MAP, None, str(tmp_path / "o.xlsx"), False, OPTS)
    assert not (tmp_path / "o.xlsx").exists()


def test_run_analysis_locked_output_is_file_locked(tmp_path, monkeypatch):
    src = _sheet(tmp_path / "in.xlsx", [("M1", "Saccular aneurysm.", "2025-01-01")])

    def locked(*a, **k):
        raise PermissionError("locked")
    monkeypatch.setattr(S, "export", locked)
    with pytest.raises(S.FileLockedError, match="open in Excel"):
        S.run_analysis(BASE, str(src), True, MAP, None, str(tmp_path / "o.xlsx"), False, OPTS)


# --------------------------------------------------------------------------- review sample
def test_review_plan_needs_results():
    with pytest.raises(S.InputError):
        S.plan_review_sample([], POL)


def test_review_plan_records_seed_and_unit():
    res = cohort()
    p = S.plan_review_sample(res, POL, seed=7)
    assert p.seed == 7 and p.unit == "patient" and 7 in p.design.values()
    p2 = S.plan_review_sample(res, POL, seed=7)
    assert [r.source for r in p.sample] == [r.source for r in p2.sample]      # same seed, same sample


def test_review_sample_files_and_name_checks(tmp_path):
    f = S.review_sample_files(tmp_path / "R.xlsx", "Dr A, Dr B", tmp_path / "keys")
    assert [w.name for w in f.workbooks] == ["R - Dr A.xlsx", "R - Dr B.xlsx"] and not f.existing
    with pytest.raises(S.InputError, match="same name"):
        S.review_sample_files(tmp_path / "R.xlsx", "A, a", tmp_path / "keys")


def test_create_review_sample_requires_privacy_and_refuses_overwrite(tmp_path):
    res = cohort()
    plan = S.plan_review_sample(res, POL, seed=3)
    files = S.review_sample_files(tmp_path / "R.xlsx", "Reviewer 1", tmp_path / "keys")
    with pytest.raises(S.InputError):
        S.create_review_sample(plan, tmp_path / "R.xlsx", res, POL, None, files, None)
    priv = {"decisions": {i["key"]: {"action": "redact"} for i in plan.privacy_items}, "acknowledged_by": "t"}
    S.create_review_sample(plan, tmp_path / "R.xlsx", res, POL, None, files, priv)
    assert (tmp_path / "R.xlsx").exists() and files.key_path.exists()
    files2 = S.review_sample_files(tmp_path / "R.xlsx", "Reviewer 1", tmp_path / "keys")
    assert files2.existing
    with pytest.raises(S.RefusedError, match="already exist"):
        S.create_review_sample(plan, tmp_path / "R.xlsx", res, POL, None, files2, priv)


def test_create_review_sample_export_failure_is_typed_and_writes_nothing(tmp_path, monkeypatch):
    res = cohort()
    plan = S.plan_review_sample(res, POL, seed=3)
    files = S.review_sample_files(tmp_path / "R.xlsx", "Reviewer 1", tmp_path / "keys")
    priv = {"decisions": {i["key"]: {"action": "redact"} for i in plan.privacy_items}, "acknowledged_by": "t"}

    def boom(*a, **k):
        raise ReviewExportError("disk failed") from OSError("disk")
    monkeypatch.setattr(S, "export_review", boom)
    with pytest.raises(S.OperationFailedError, match="disk failed"):
        S.create_review_sample(plan, tmp_path / "R.xlsx", res, POL, None, files, priv)
    assert not (tmp_path / "R.xlsx").exists() and not files.key_path.exists()


# --------------------------------------------------------------------------- reviewer labels
def _two(tmp_path):
    res = cohort()
    s, d = design_for(res, PICKS)
    _w, k = export_review(s, tmp_path / "R.xlsx", d, res, POL, reviewers=["Dr A", "Dr B"])
    return res, reviewer_paths(tmp_path / "R.xlsx", ["Dr A", "Dr B"]), k


def _answers(k, vals):
    return {c.upper(): v for c, v in zip(sorted(read_design(k)["crosswalk"]), vals)}


def _load(res, f, k):
    st, info = _read(f)
    info["sha256"] = sha256_file(f)
    return S.load_reviewer_labels(res, POL, None, st["labels"], REVIEW_ID, 0, DESIGN_ACCIO, info["Design ID"],
                                  workbook=info, states=st, key_path=k)


def _second(res, first, f):
    st, info = _read(f)
    info["sha256"] = sha256_file(f)
    return S.load_second_reviewer(res, POL, first.rater1, first.val, st["labels"], REVIEW_ID, info["Design ID"],
                                  workbook=info, states=st)


def test_reviewer_labels_load_with_their_key(tmp_path):
    res, (w1, _w2), k = _two(tmp_path)
    one = _load(res, _fill(w1, tmp_path / "a.xlsx", _answers(k, ["P", "N", "I", "P", ""])), k)
    assert one.val["reference"]["Reference standard"] == REF_SINGLE and not one.warning
    assert one.rater1["coded"] and one.rater1["key_design"] is not None
    # Indeterminate and Missing are never turned into Negative: only the P/N answers become labels
    assert sorted(one.labels.values()) == [False, True, True]


def test_coded_workbook_without_key_is_refused(tmp_path):
    res, (w1, _w2), k = _two(tmp_path)
    st, info = _read(_fill(w1, tmp_path / "a.xlsx", _answers(k, ["P", "N", "N", "P", "N"])))
    with pytest.raises(S.InputError, match="key file"):
        S.load_reviewer_labels(res, POL, None, st["labels"], REVIEW_ID, 0, DESIGN_ACCIO, info["Design ID"],
                               workbook=info, states=st, key_path=None)


def test_wrong_key_is_integrity_error(tmp_path):
    res, (w1, _w2), _k = _two(tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    s2, d2 = design_for(res, ["a1", "b1"])
    _w, k2 = export_review(s2, other / "X.xlsx", d2, res, POL)
    st, info = _read(_fill(w1, tmp_path / "a.xlsx", {}))
    with pytest.raises(S.IntegrityError):
        S.load_reviewer_labels(res, POL, None, st["labels"], REVIEW_ID, 0, DESIGN_ACCIO, info["Design ID"],
                               workbook=info, states=st, key_path=k2)


def test_same_file_twice_is_not_two_reviewers(tmp_path):
    res, (w1, _w2), k = _two(tmp_path)
    f1 = _fill(w1, tmp_path / "a.xlsx", _answers(k, ["P", "N", "I", "P", "N"]))
    one = _load(res, f1, k)
    with pytest.raises(S.IntegrityError, match="same file"):
        _second(res, one, f1)


def test_second_reviewer_before_first_is_refused():
    with pytest.raises(S.InputError):
        S.load_second_reviewer(cohort(), POL, None, None, {}, REVIEW_ID)


def test_two_reviewers_reference_and_adjudication(tmp_path):
    res, (w1, w2), k = _two(tmp_path)
    one = _load(res, _fill(w1, tmp_path / "a.xlsx", _answers(k, ["P", "N", "N", "P", "N"])), k)
    two = _second(res, one, _fill(w2, tmp_path / "b.xlsx", _answers(k, ["P", "P", "N", "P", "N"])))
    assert two.inter_rater["units"] == 5 and len(two.inter_rater["disagreements"]) == 1
    val = dict(one.val, inter_rater=two.inter_rater)
    # disagreement never defaults to reviewer 1: nothing is learned or reported until a reference is chosen
    with pytest.raises(S.RefusedError):
        S.require_reference(two.states, None, "learn")
    with pytest.raises(S.RefusedError, match="NOT saved"):
        S.save_validation_report(val, BASE, tmp_path / "v.xlsx", two.states, None)
    assert not (tmp_path / "v.xlsx").exists()
    # the adjudicated reference cannot be formed without an adjudication
    with pytest.raises(S.InputError):
        S.apply_reference(REF_ADJ, res, POL, None, val, one.rater1, two.states)
    agreed, labels = S.apply_reference(REF_AGREED, res, POL, None, val, one.rater1, two.states)
    assert agreed["reference"]["Reference standard"] == REF_AGREED and len(labels) == 4
    r1, labels1 = S.apply_reference(REF_R1, res, POL, None, val, one.rater1, two.states)
    assert len(labels1) == 5
    # adjudication workbook: review codes only, then an untouched import decides nothing
    out, n, _flags = S.export_adjudication_workbook(val, one.rater1, tmp_path / "adj.xlsx")
    assert n == 1 and (tmp_path / "adj.xlsx").exists()
    shown = S.adjudication_shown_ids(val, one.rater1)
    assert all(str(shown(u)).upper().startswith("RV-") for u in two.inter_rater["disagreements"])
    with pytest.raises(S.IntegrityError, match="pending"):           # all-or-nothing: an open row is refused
        S.import_adjudication(tmp_path / "adj.xlsx", val, one.rater1)
    wb = openpyxl.load_workbook(tmp_path / "adj.xlsx")
    ws = next(w for w in wb.worksheets if w.cell(1, 1).value == "Review ID")
    h = [c.value for c in ws[1]]
    ws.cell(2, h.index("Adjudication status") + 1, "adjudicated")
    ws.cell(2, h.index("Final adjudicated label (1 / 0 / I)") + 1, 1)
    ws.cell(2, h.index("Reason for the final label") + 1, "synthetic test decision")
    wb.save(tmp_path / "adj.xlsx")
    decisions, adj_id, decided = S.import_adjudication(tmp_path / "adj.xlsx", val, one.rater1)
    assert adj_id and decided == 1 and set(decisions) == set(two.inter_rater["disagreements"])
    adj, labels_adj = S.apply_reference(REF_ADJ, res, POL, None, val, one.rater1, two.states, decisions, adj_id)
    assert adj["reference"]["Adjudication ID"] == adj_id and len(labels_adj) == 5
    S.save_validation_report(r1, BASE, tmp_path / "v.xlsx", two.states, REF_R1)
    assert (tmp_path / "v.xlsx").exists()


def test_adjudication_before_two_reviewers_is_refused(tmp_path):
    with pytest.raises(S.InputError):
        S.export_adjudication_workbook({}, {}, tmp_path / "x.xlsx")
    with pytest.raises(S.InputError):
        S.import_adjudication(tmp_path / "x.xlsx", {}, {})


# --------------------------------------------------------------------------- learning and training guard
def test_learned_profile_refused_on_its_training_patients():
    train = _cohort("T")
    prof, _d = _learned(train)
    with pytest.raises(S.RefusedError, match="Validation refused"):
        S.profile_guard(prof, train, _labels(train), "MRN", POL)
    info = S.profile_guard(prof, _cohort("V"), _labels(_cohort("V")), "MRN", POL)
    assert info["Training / validation overlap"].startswith("none")


def test_learn_profile_saves_a_new_profile(tmp_path):
    res = _cohort("L")
    val = {"key": "MRN", "reference": {"Reference standard": REF_SINGLE}}
    path, d, _summary = S.learn_profile(res, val, _labels(res), BASE, POL, tmp_path)
    assert path.exists() and Profile.load(path).name == d["name"] != BASE.name


def test_learn_profile_with_too_few_labels_is_input_error(tmp_path):
    res = _cohort("F", n=4)
    val = {"key": "MRN", "reference": {"Reference standard": REF_SINGLE}}
    with pytest.raises(S.InputError):
        S.learn_profile(res, val, _labels(res), BASE, POL, tmp_path)
    assert not os.listdir(tmp_path)


def test_validation_report_needs_labels(tmp_path):
    with pytest.raises(S.InputError):
        S.save_validation_report(None, BASE, tmp_path / "v.xlsx")
