"""1.8.8 F9: a learned profile records its training cohort (salted patient hashes, label source, design,
configuration, version) and is never validated on its own training patients; learned profiles made before 1.8.8
are reported as unverified. Synthetic data only."""
import json

from accio.engine import Profile, analyze
from accio.research import learn_weights, profile_provenance_status, training_overlap
from test_integrity_186 import _app

BASE = Profile.from_dict({"name": "Test", "likely_threshold": 2, "possible_threshold": 1,
                          "concepts": [{"name": "aneurysm", "weight": 2, "terms": ["aneurysm"]},
                                       {"name": "sac", "weight": 1, "terms": ["saccular"]}]})


def _cohort(prefix, n=24):
    out = []
    for i in range(n):
        pos = i % 2 == 0
        text = ("Saccular aneurysm of the left MCA, 6 mm." if pos else "No aneurysm. Normal vessels.") \
            if i % 5 else ("Possible aneurysm." if pos else "Saccular outpouching? No aneurysm.")
        out.append(analyze(text, BASE, report_id=f"{prefix}{i}", source=f"{prefix}{i}",
                           meta={"MRN": f"{prefix}{i:05d}", "Report date": "2025-01-01"}))
    return out


def _labels(results):
    return {r.meta["MRN"]: (i % 2 == 0) for i, r in enumerate(results)}


def _learned(results):
    d, _summary = learn_weights(results, _labels(results), "MRN", BASE, label_source="Reviewer 1 labels",
                                design_id="D-1")
    return Profile.from_dict(d), d


def test_learned_profile_records_provenance_without_identifiers(tmp_path):
    res = _cohort("TR")
    prof, d = _learned(res)
    pv = prof.provenance
    assert pv["kind"] == "learned profile" and pv["training reports"] == 24 and pv["training patients"] == 24
    assert pv["label source"] == "Reviewer 1 labels" and pv["design id"] == "D-1"
    assert pv["labels matched by"] == "MRN" and pv["accio version"] and pv["provenance version"] == "1"
    assert len(pv["training patient hashes"]) == 24
    text = json.dumps(d)
    assert not any(r.meta["MRN"] in text for r in res)                    # no MRN in the profile
    from accio.research import _patient_salt
    assert _patient_salt()[0] not in text                                # the salt never leaves the app area
    prof.save(tmp_path / "p.json")                                       # survives save / load
    assert Profile.load(tmp_path / "p.json").provenance == pv


def test_overlap_detected_and_disjoint_cohort_passes():
    train = _cohort("TR")
    prof, _d = _learned(train)
    ov = training_overlap(prof, train, _labels(train), "MRN")
    assert ov == {"checked": True, "overlap": 24, "validation patients": 24, "reason": ""}
    other = _cohort("VA")
    assert training_overlap(prof, other, _labels(other), "MRN")["overlap"] == 0
    half = train[:6] + other[:6]
    assert training_overlap(prof, half, _labels(half), "MRN")["overlap"] == 6


def test_profile_from_another_installation_cannot_be_checked(monkeypatch, tmp_path):
    train = _cohort("TR")
    prof, _d = _learned(train)
    monkeypatch.setenv("ACCIO_DATA_DIR", str(tmp_path / "other-install"))   # a different salt
    ov = training_overlap(prof, train, _labels(train), "MRN")
    assert not ov["checked"] and "another Accio installation" in ov["reason"]


def test_old_learned_profile_is_unverified():
    old = Profile.from_dict({"name": "Test (learned)", "description": "Weights learned by logistic regression",
                             "concepts": []})
    assert profile_provenance_status(old)["status"] == "unverified"
    assert profile_provenance_status(BASE)["status"] == "not learned"
    prof, _d = _learned(_cohort("TR"))
    assert profile_provenance_status(prof)["status"] == "verified"


def _load_r1(monkeypatch, results, prof):
    msgs = []
    app = _app(monkeypatch, results, msgs)
    app.current_profile = lambda: prof
    labels = _labels(results)
    app._labels_loaded(labels, "MRN", 0)
    return app, msgs


def test_gui_refuses_validation_on_training_patients(monkeypatch):
    train = _cohort("TR")
    prof, _d = _learned(train)
    app, msgs = _load_r1(monkeypatch, train, prof)
    assert msgs[-1][0] == "showerror" and "24 of the 24 patients" in msgs[-1][1]
    assert app.val == {"sentinel": True} and app.labels1 == {"previous": True}      # nothing changed


def test_gui_accepts_separate_sample_and_reports_provenance(monkeypatch):
    prof, _d = _learned(_cohort("TR"))
    other = _cohort("VA")
    app, msgs = _load_r1(monkeypatch, other, prof)
    assert not [m for m in msgs if m[0] == "showerror"]
    pp = app.val["profile provenance"]
    assert pp["Training / validation overlap"].startswith("none") and "24 patients" in pp["Profile provenance"]


def test_gui_marks_old_learned_profile_unverified(monkeypatch):
    old = Profile.from_dict({"name": "Test (learned)", "description": "Weights learned", "concepts": []})
    res = _cohort("VA")
    app, msgs = _load_r1(monkeypatch, res, old)
    assert app.val["profile provenance"]["Training / validation overlap"].startswith("unknown")
