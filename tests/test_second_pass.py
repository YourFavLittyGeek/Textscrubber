"""Second-pass regression matrix (v1.8.1). Expected values are worked out by hand in the comments, not by
calling the function under test."""
import re
from pathlib import Path

import pytest

from accio import followup
from accio.dates import AMBIGUOUS, DMY, INVALID, MDY, normalize_report_dates, parse_date
from accio.eligibility import (EXCLUDE_CONFIRMED, EXCLUDE_CONFIRMED_AND_SUSPECTED, INCLUDE_ALL, LATEST,
                               EARLIEST, eligible, exclusions, representative)
from accio.engine import Profile, Result, analyze
from accio.ingest import EXTRACTED, FAILED, PARTIAL, PASSWORD, SCANNED, extract_document
from accio.pipeline import INCOMPLETE_UNLIKELY, guard_incomplete, prepare_reports
from accio.research import (DESIGN_ACCIO, strata_rows, cohort_counts, collect_labels, grouped_cv, match_labels,
                            patient_rollup, review_sample, sampling_design, validate)

ROOT = Path(__file__).resolve().parent.parent


def R(mrn, cls, score=0, date="", src="", acc="", **meta):
    m = {k: v for k, v in (("MRN", mrn), ("Report date", date), ("Accession", acc)) if v}
    m.update({k.replace("_", " "): v for k, v in meta.items()})
    return Result(report_id=src, source=src, text="", score=score, classification=cls, requirement_met=True,
                  found={}, hits=[], meta=m)


# --------------------------------------------------------------------------- #
# 1. One duplicate policy across every research module
# --------------------------------------------------------------------------- #
def _cohort():
    """Patient A: Likely report + its CONFIRMED duplicate (also Likely) + an Unlikely later report.
    Patient B: Unlikely report + a SUSPECTED duplicate that Accio called Possible.
    Patient C: one Unlikely report.  No-MRN: two Unlikely reports (two separate patients)."""
    return [
        R("A", "Likely", 9, "2025-01-01", "a1", "X1"),
        R("A", "Likely", 9, "2025-01-01", "a2", "X1", Duplicate="Exact duplicate (same patient, date and text): a1"),
        R("A", "Unlikely", 0, "2025-06-01", "a3", "X3"),
        R("B", "Unlikely", 0, "2025-02-01", "b1", "Y1"),
        R("B", "Possible", 2, "2025-03-01", "b2", "Y2", Duplicate_check="Same text on a different date: b1"),
        R("C", "Unlikely", 0, "2025-01-05", "c1", "Z1"),
        R("", "Unlikely", 0, "", "n1"),
        R("", "Unlikely", 0, "", "n2"),
    ]


@pytest.mark.parametrize("policy, reports, patients, classes", [
    # A: Likely; B: Possible (b2 counts); C; n1; n2 -> 5 patients
    (EXCLUDE_CONFIRMED, 7, 5, {"Likely": 1, "Possible": 1, "Unlikely": 3}),
    # b2 left out -> B is Unlikely
    (EXCLUDE_CONFIRMED_AND_SUSPECTED, 6, 5, {"Likely": 1, "Possible": 0, "Unlikely": 4}),
    (INCLUDE_ALL, 8, 5, {"Likely": 1, "Possible": 1, "Unlikely": 3}),
])
def test_every_module_uses_the_same_cohort(policy, reports, patients, classes):
    res = _cohort()
    assert len(eligible(res, policy)) == reports
    rows = patient_rollup(res, policy)
    assert len(rows) == patients
    assert {c: sum(d["Patient classification"] == c for d in rows) for c in classes} == classes
    assert cohort_counts(res, "MRN", policy) == classes
    sample = review_sample(res, {"Likely": 10, "Possible": 10, "Unlikely": 10}, policy=policy)
    assert len(sample) == patients                      # every eligible patient once
    labels = {"A": True, "B": False, "C": False}
    assert len(match_labels(res, labels, "MRN", policy)) == 3
    # report-level: the confirmed duplicate a2 shares accession X1 with a1 -> one labelled row only
    assert len(match_labels(res, {"X1": True}, "Accession", policy)) == 1
    # report-level cohort counts = eligible reports by class
    rc = cohort_counts(res, "Accession", policy)
    assert sum(rc.values()) == reports
    # the rollup's report count adds up to the eligible reports
    assert sum(d["Reports"] for d in rows) == reports


def test_exclusions_are_traceable_and_nothing_is_deleted():
    res = _cohort()
    ex = exclusions(res, EXCLUDE_CONFIRMED_AND_SUSPECTED, when="2026-01-01 00:00")
    assert [(e["Report"], e["Status"], e["Representative report"]) for e in ex] == [
        ("a2", "confirmed duplicate", "a1"), ("b2", "suspected duplicate", "b1")]
    assert all(e["Policy"] == EXCLUDE_CONFIRMED_AND_SUSPECTED and e["Processed"] for e in ex)
    assert len(res) == 8                                # source list untouched


def test_patient_endpoints_are_distinct():
    rs = [R("A", "Likely", 9, "2025-01-01", "1"), R("A", "Unlikely", 0, "2025-06-01", "2"),
          R("A", "Possible", 2, "", "3")]
    assert representative(rs).source == "1"             # highest
    assert representative(rs, LATEST).source == "2"     # latest DATED report (undated never "latest")
    assert representative(rs, EARLIEST).source == "1"
    row = patient_rollup(rs)[0]
    assert (row["Patient classification"], row["Latest report class"], row["Earliest report class"]) == (
        "Likely", "Unlikely", "Likely")


def test_conflicting_and_repeated_labels():
    labels, info = collect_labels([("00123", "yes"), ("123", "no"), ("7", "1"), ("7", "1"), ("8", "indeterminate")])
    assert labels == {"7": True}                        # 123 labelled both ways -> left out, never guessed
    assert info == {"unrecognised": 0, "conflicting": 1, "repeated": 2, "indeterminate": 1}   # 1.8.5: "indeterminate" is its own answer


# --------------------------------------------------------------------------- #
# 2. Duplicate detection: Unicode, identity
# --------------------------------------------------------------------------- #
def rep(mrn, date, text, row, sha=""):
    meta = {"MRN": mrn, "Report date": date} if mrn else {"Report date": date}
    if sha:
        meta["File SHA-256"] = sha
    return (mrn, f"f row {row}", text, meta)


@pytest.mark.parametrize("a, b, same", [
    ("نزف دماغي حاد", "نزيف دماغي حاد", False),               # Arabic: different words
    ("نزف دماغي حاد.", "نزف  دماغي حاد", True),                # punctuation / spacing only
    ("Lésion de 1,5 mm", "Lesion de 15 mm", False),           # accent and decimal kept
    ("Œdème péri-lésionnel", "œdème péri lésionnel", True),    # case + hyphen only
    ("Aneurysm 5 mm", "aneurysm 5mm", True),
    ("Microbleed × 2", "Microbleed × 3", False),
    ("Normal study — no bleed", "Normal study – no bleed", True),
    ("No hemorrhage", "Hemorrhage", False),
])
def test_unicode_normalisation(a, b, same):
    st = followup.find_duplicates([rep("1", "2025-01-01", a, 2), rep("1", "2025-01-01", b, 3)])
    assert (st.get(1, ("",))[0] == "Exact duplicate (same patient, date and text)") is same


def test_identical_text_other_patient_never_removed():
    reps = [rep("1", "2025-01-01", "Normal brain MRI.", 2), rep("2", "2025-01-01", "Normal brain MRI.", 3)]
    out, removed, _ = followup.apply_duplicates(reps, "remove")
    assert len(out) == 2 and not removed
    assert "different patient" in out[1][3]["Duplicate check"]


def test_identical_file_is_not_patient_identity():
    reps = [rep("1", "2025-01-01", "x", 2, sha="h"), rep("2", "2025-01-01", "x", 3, sha="h"),
            rep("1", "2025-01-01", "x", 4, sha="h")]
    st = {i: s for i, (s, _k) in followup.find_duplicates(reps).items()}
    assert st[1] == "Identical file filed under different MRNs (check)"
    assert st[2] == "Identical file"
    out, removed, _ = followup.apply_duplicates(reps, "remove")
    assert [r[1] for r in out] == ["f row 2", "f row 3"] and len(removed) == 1


def test_repeated_reports_and_accessions_keep_longitudinal_records():
    reps = [rep("1", "2025-01-01", "Aneurysm 5 mm.", 2), rep("1", "2025-07-01", "Aneurysm 5 mm.", 3),
            rep("1", "2026-01-01", "Aneurysm 6 mm.", 4)]
    out, removed, _ = followup.apply_duplicates(reps, "remove")
    assert len(out) == 3 and not removed


# --------------------------------------------------------------------------- #
# 3. Partial and failed extraction
# --------------------------------------------------------------------------- #
def _multi_pdf(path, pages, password=None):
    """pages: list of text or None (blank / image-only page)."""
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
    w = PdfWriter()
    font = None
    for t in pages:
        w.add_blank_page(300, 300)
        if t:
            pg = w.pages[-1]
            if font is None:
                font = w._add_object(DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                                       NameObject("/Subtype"): NameObject("/Type1"),
                                                       NameObject("/BaseFont"): NameObject("/Helvetica")}))
            pg[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject(
                {NameObject("/F1"): font})})
            s = DecodedStreamObject()
            s.set_data(f"BT /F1 10 Tf 10 100 Td ({t}) Tj ET".encode())
            pg[NameObject("/Contents")] = w._add_object(s)
    if password:
        w.encrypt(password)
    with open(path, "wb") as fh:
        w.write(fh)


TXT = "Findings: there are multiple lobar microbleeds and cortical superficial siderosis."


def test_pdf_extraction_statuses(tmp_path, monkeypatch):
    _multi_pdf(tmp_path / "all.pdf", [TXT, TXT])
    _multi_pdf(tmp_path / "scan.pdf", [None, None])
    _multi_pdf(tmp_path / "later_scanned.pdf", [TXT, None])
    _multi_pdf(tmp_path / "gap.pdf", [TXT, None, TXT])
    _multi_pdf(tmp_path / "locked.pdf", [TXT], password="pw")
    (tmp_path / "corrupt.pdf").write_bytes(b"%PDF-1.4 garbage")
    _multi_pdf(tmp_path / "big.pdf", [TXT] * 300)
    st = {p.name: extract_document(p) for p in tmp_path.iterdir()}
    assert st["all.pdf"][1] == EXTRACTED
    assert st["scan.pdf"][1] == SCANNED
    assert st["later_scanned.pdf"][1] == PARTIAL and "page(s) 2 " in st["later_scanned.pdf"][2]
    assert st["gap.pdf"][1] == PARTIAL and "page(s) 2 " in st["gap.pdf"][2]
    assert st["locked.pdf"][1] == PASSWORD
    assert st["corrupt.pdf"][1] == FAILED and st["corrupt.pdf"][0] == ""
    assert st["big.pdf"][1] == EXTRACTED and st["big.pdf"][0].count("microbleeds") == 300

    from pypdf import PageObject
    orig = PageObject.extract_text

    def boom(self, *a, **k):
        if "BOOM" in str(self.get_contents().get_data()):
            raise ValueError("damaged page")
        return orig(self, *a, **k)
    monkeypatch.setattr(PageObject, "extract_text", boom)
    _multi_pdf(tmp_path / "one_fails.pdf", [TXT, "BOOM"])
    text, status, detail = extract_document(tmp_path / "one_fails.pdf")
    assert status == PARTIAL and "page(s) 2 could not be read" in detail and "microbleeds" in text


def test_partial_pdf_never_definitive_negative(tmp_path):
    prof = Profile.load(ROOT / "profiles" / "Inflammatory CAA.json")
    _multi_pdf(tmp_path / "neg_partial.pdf", ["Normal study of the brain without abnormality.", None])
    _multi_pdf(tmp_path / "pos_partial.pdf", [TXT, None])
    _multi_pdf(tmp_path / "neg_full.pdf", ["Normal study of the brain without abnormality."])
    prep = prepare_reports(tmp_path, False)
    res = [analyze(t, prof, i, s, m) for i, s, t, m in prep.reports]
    kept, info = guard_incomplete(res, prep.problems)
    names = {r.source: r for r in kept}
    assert "neg_partial.pdf" not in names                         # not shown as Unlikely
    assert any(p["File"] == "neg_partial.pdf" and p["Status"] == INCOMPLETE_UNLIKELY for p in prep.problems)
    assert names["neg_full.pdf"].classification == "Unlikely"
    pos = names["pos_partial.pdf"]
    assert pos.classification != "Unlikely" and "partial extraction" in pos.meta["Classification note"]
    # partial documents do not enter research denominators by default
    assert [r.source for r in eligible(kept)] == ["neg_full.pdf"]
    # explicit override is recorded
    res2 = [analyze(t, prof, i, s, m) for i, s, t, m in prep.reports]
    kept2, info2 = guard_incomplete(res2, [], include_incomplete=True)
    assert len(kept2) == 3 and "override" in info2["Partially extracted documents"]


# --------------------------------------------------------------------------- #
# 4. Dates and timestamps
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("raw, order, iso", [
    ("2026-03-04", None, "2026-03-04"),
    ("04/03/2026", DMY, "2026-03-04"), ("04/03/2026", MDY, "2026-04-03"),
    ("03/04/2026", DMY, "2026-04-03"),
    ("15/03/2026", None, "2026-03-15"), ("03/15/2026", None, "2026-03-15"),
    ("2024-02-29", None, "2024-02-29"),
    ("2026-03-04 23:59", None, "2026-03-04 23:59"),
    ("2026-03-04T23:59:59Z", None, "2026-03-04 23:59"),
    ("2026-03-04 10:00:00+05:30", None, "2026-03-04 10:00"),
    ("46085", None, "2026-03-04"),
])
def test_valid_dates(raw, order, iso):
    assert parse_date(raw, order or "auto")[0] == iso


@pytest.mark.parametrize("raw, status", [
    ("2026-02-29", INVALID), ("2026-03-04 99:99", INVALID), ("2026-03-04 12:75", INVALID),
    ("2026-03-04 12:30:60", INVALID), ("2026-03-04 24:00", INVALID), ("2026-03-04 10:00+15:00", INVALID),
    ("04/03/2026 25:10", INVALID), ("04/03/2026", AMBIGUOUS), ("04/03/2026 10:10", AMBIGUOUS),
    ("", "missing"),
])
def test_rejected_dates(raw, status):
    assert parse_date(raw, "auto") == ("", status)


def test_invalid_dates_never_enter_followup_order():
    prof = Profile.load(ROOT / "profiles" / "Intracranial aneurysm (example).json")
    reps = [("1", "r1", "Left MCA aneurysm 4 mm.", {"MRN": "1", "Report date": "2025-01-01"}),
            ("1", "r2", "Left MCA aneurysm 9 mm.", {"MRN": "1", "Report date": "2025-13-01"}),     # invalid
            ("1", "r3", "Left MCA aneurysm 6 mm.", {"MRN": "1", "Report date": "2026-01-01 10:00"})]
    reps, _ = normalize_report_dates(reps)
    res = [analyze(t, prof, i, s, m) for i, s, t, m in reps]
    rows = followup.measurement_followup(res, prof, policy="exclude_confirmed")
    row = next(d for d in rows if d.get("Location") == "Left MCA")
    assert (row["First value"], row["Last value"], row["Reports measured"]) == (4, 6, 2)                # 9 mm with an invalid date is not used
    assert [r.source for r, _ in followup.undated_in_followup(res, policy="exclude_confirmed")] == ["r2"]


# --------------------------------------------------------------------------- #
# 5. Statistics: sampling provenance, weights only for a known design, no leakage
# --------------------------------------------------------------------------- #
def _stat_cohort():
    """20 patients: 4 Likely (3 true positives, 1 FP), 6 Possible, 10 Unlikely (1 false negative)."""
    res, truth = [], {}
    for i in range(4):
        res.append(R(f"L{i}", "Likely", 9, src=f"l{i}"))
        truth[f"L{i}"] = i < 3
    for i in range(6):
        res.append(R(f"P{i}", "Possible", 2, src=f"p{i}"))
        truth[f"P{i}"] = i < 2
    for i in range(10):
        res.append(R(f"U{i}", "Unlikely", 0, src=f"u{i}"))
        truth[f"U{i}"] = i < 1
    return res, truth


def test_design_and_inclusion_probabilities():
    res, _ = _stat_cohort()
    per = {"Likely": 2, "Possible": 3, "Unlikely": 5}
    s = review_sample(res, per, seed=7)
    d = sampling_design(res, s, per, 7, "patient")
    st = {r["Stratum (Accio class)"]: r for r in d["strata"]}
    assert (st["Likely"]["Eligible"], st["Likely"]["Sampled"], st["Likely"]["Inclusion probability"]) == (4, 2, 0.5)
    assert st["Unlikely"]["Sampling weight"] == 2.0 and st["Possible"]["Inclusion probability"] == 0.5
    assert d["Random seed"] == 7 and d["Sampling unit"].startswith("patient")


def test_weighted_only_with_known_design_and_hand_computed():
    res, truth = _stat_cohort()
    # label everyone except Unlikely U5..U9 (sample 5 of 10 Unlikely, with U0 the false negative included)
    labels = {k: v for k, v in truth.items() if not (k.startswith("U") and int(k[1:]) >= 5)}
    v_unknown = validate(res, labels, "MRN")
    assert "strict_w" not in v_unknown and "not known" in v_unknown["weighted_note"]
    st = strata_rows({"Likely": 4, "Possible": 6, "Unlikely": 10}, {"Likely": 4, "Possible": 6, "Unlikely": 5})
    v = validate(res, labels, "MRN", design=DESIGN_ACCIO, provenance={"verified": True, "strata": st})
    # Lenient (Likely+Possible positive). Weights: Likely 4/4=1, Possible 6/6=1, Unlikely 10/5=2.
    # TP = 3 + 2 = 5; FN = 1 (U0) * 2 = 2 -> sensitivity 5/7
    assert v["lenient_w"]["Sensitivity"][0] == pytest.approx(5 / 7)
    # Unweighted: FN = 1 -> 5/6
    assert v["lenient"]["Sensitivity"][0] == pytest.approx(5 / 6)


def test_grouped_cv_has_no_patient_leakage(monkeypatch):
    seen = []
    import accio.research as rs
    orig = rs._fit_points

    def spy(X, y, profile):
        seen.append(len(X))
        return orig(X, y, profile)
    monkeypatch.setattr(rs, "_fit_points", spy)
    prof = Profile.from_dict({"name": "t", "concepts": [{"name": "A", "weight": 3, "terms": ["a"]}]})
    # 10 patients x 3 reports each; a patient's reports must all be in train or all in test
    X = [[float(i % 2)] for i in range(30)]
    y = [i % 2 for i in range(30)]
    groups = [f"p{i // 3}" for i in range(30)]
    # make each patient's rows identical in label so leakage would be detectable via fold sizes
    cv = grouped_cv(X, y, groups, prof, k=5)
    assert cv["n"] == 30
    assert all(n % 3 == 0 for n in seen)                 # training sets hold whole patients only


# --------------------------------------------------------------------------- #
# 6. Documentation and version consistency
# --------------------------------------------------------------------------- #
def test_versions_agree():
    import accio
    v = accio.__version__
    assert f'#define AppVersion "{v}"' in (ROOT / "installer.iss").read_text(encoding="utf-8-sig")
    assert f'#define AppVersion "{v}"' in (ROOT / "installer-web.iss").read_text(encoding="utf-8-sig")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert readme.startswith(f"# Accio v{v}")
    install = re.findall(r"Accio-Setup-([\d.]+)\.exe", readme.split("## What's new")[0])
    assert all(x == v for x in install)
    assert f"## {v}" in (ROOT / "docs" / "audit" / "CHANGELOG.md").read_text(encoding="utf-8")


def test_ci_runs_on_active_branch_and_pull_requests():
    wf = (ROOT / ".github" / "workflows" / "build-windows.yml").read_text()
    assert "claude/accio-audit-rebuild" in wf and "pull_request" in wf and "pytest" in wf
