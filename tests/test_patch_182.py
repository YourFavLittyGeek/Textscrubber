"""1.8.2: one cohort through every follow-up calculation, verified sampling provenance, mixed identifiers.
Expected numbers are written out by hand from the fixture below."""
from pathlib import Path

import pytest
from openpyxl import load_workbook

from accio.engine import Profile, analyze
from accio.export import export, export_review
from accio.research import (DESIGN_ACCIO, REVIEW_ID, provenance, read_design, review_sample, sampling_design, validate,
                            verify_design)

ROOT = Path(__file__).resolve().parent.parent
P = Profile.load(ROOT / "profiles" / "Intracranial aneurysm (example).json")
CONF = "Exact duplicate (same patient, date and text): a1"
SUSP = "Same text as another report of this patient on a different date (kept: follow-up): b1"


def R(src, mrn, date, text, **meta):
    m = {"Report date": date, **{k.replace("_", " "): v for k, v in meta.items()}}
    if mrn:
        m["MRN"] = mrn
    return analyze(text, P, src, src, m)


def cohort():
    """A: a1 (5 mm), a2 CONFIRMED duplicate with a different size (9 mm, Left MCA) and a different date,
       a3 (6 mm).  B: b1 no aneurysm, b2 SUSPECTED duplicate with a Left PCOM aneurysm, b3 no aneurysm."""
    return [R("a1", "A", "2025-01-01", "Left MCA aneurysm 5 mm."),
            R("a2", "A", "2025-06-01", "Left MCA aneurysm 9 mm.", Duplicate=CONF),
            R("a3", "A", "2026-01-01", "Left MCA aneurysm 6 mm."),
            R("b1", "B", "2025-01-01", "No aneurysm."),
            R("b2", "B", "2025-03-01", "Left PCOM aneurysm 4 mm.", Duplicate_check=SUSP),
            R("b3", "B", "2025-09-01", "No aneurysm.")]


def sheets(path):
    wb = load_workbook(path, read_only=True)
    out = {}
    for n in wb.sheetnames:
        rows = list(wb[n].iter_rows(values_only=True))
        out[n] = [dict(zip(rows[0], r)) for r in rows[1:]] if rows and rows[0] and n != "Study summary" else rows
    return out


EXPECT = {
    # policy: (A reports, B reports, A MCA (first, last, n), B has PCOM row, B class path, excluded, research n)
    "exclude_confirmed": (2, 3, (5, 6, 2), True, "Unlikely → Likely → Unlikely", ["a2"], 5),
    "exclude_confirmed_and_suspected": (2, 2, (5, 6, 2), False, "Unlikely → Unlikely", ["a2", "b2"], 4),
    "include_all": (3, 3, (5, 6, 3), True, "Unlikely → Likely → Unlikely", [], 6),
}


@pytest.mark.parametrize("policy", list(EXPECT))
def test_one_cohort_through_every_sheet(tmp_path, policy):
    na, nb, mca, pcom, bpath, excluded, n_research = EXPECT[policy]
    out = tmp_path / "o.xlsx"
    export(cohort(), P, out, run_info={"Duplicate policy (research analyses)": policy})
    s = sheets(out)
    pats = {d["MRN"]: d for d in s["Patients"]}
    assert (pats["A"]["Reports"], pats["B"]["Reports"]) == (na, nb)
    fu = [d for d in s["Follow-up"] if d["MRN"] == "A" and d["Location"] == "Left MCA"
          and d["Measurement"] == "Largest aneurysm size (mm)"][0]
    assert (fu["First value"], fu["Last value"], fu["Reports measured"]) == mca
    assert any(d["MRN"] == "B" and d["Location"] == "Left PCOM" for d in s["Follow-up"]) is pcom
    tl = [d["MRN"] for d in s["Timeline"]]
    assert (tl.count("A"), tl.count("B")) == (na, nb)
    ff = {d["Concept"]: d for d in s["Follow-up findings"] if d["MRN"] == "B"}
    assert ff and all(d["Reports"] == nb for d in ff.values())
    paths = [v for d in s["Patients"] if d["MRN"] == "B" for k, v in d.items() if k == "Class over time"]
    assert paths == [bpath]
    ex = [d["Report"] for d in s.get("Exclusions", []) if d["Status"] != "follow-up only"]
    assert ex == excluded
    flow = {r[0]: r[1] for r in s["Study summary"] if len(r) > 1 and r[0]}
    assert flow["Reports in research analyses"] == n_research
    run = {d["Item"]: d["Value"] for d in s["Run info"]}
    assert run["Duplicate policy (research analyses)"].startswith(policy + ":")


# --------------------------------------------------------------------------- #
# Sampling provenance
# --------------------------------------------------------------------------- #
def big():
    rs = [R(f"l{i}", f"M{i}", "2025-01-01", "Left MCA aneurysm 5 mm.") for i in range(6)]
    rs += [R(f"u{i}", f"N{i}", "2025-01-01", "No aneurysm.") for i in range(10)]
    rs += [R(f"x{i}", "", "2025-01-01", "No aneurysm.") for i in range(4)]          # no MRN
    return rs


def make_sample(tmp_path, res, policy="exclude_confirmed"):
    per = {"Likely": 3, "Possible": 3, "Unlikely": 6}
    s = review_sample(res, per, policy=policy)
    d = sampling_design(res, s, per, 2026, "patient", policy)
    path, key = export_review(s, tmp_path / "rev.xlsx", d, res, policy, pseudonymous=False)
    return s, d, path, key


def fill_labels(path, value=lambda rid: 1):
    wb = load_workbook(path)
    ws = wb["Patient labels"] if "Patient labels" in wb.sheetnames else wb["Review"]   # 1.8.4 layout
    head = [c.value for c in ws[1]]
    ci = head.index("Review ID")
    labels = {}
    for row in ws.iter_rows(min_row=2):
        labels[row[ci].value] = bool(value(row[ci].value))
    design_id = dict((r[0].value, r[1].value) for r in wb["About"].iter_rows())["Design ID"]
    return labels, design_id


def test_verified_sample_gives_weighted_estimates(tmp_path):
    res = big()
    s, d, path, key = make_sample(tmp_path, res)
    labels, did = fill_labels(path, lambda rid: str(rid).startswith("M"))
    prov = provenance(read_design(key), res, "exclude_confirmed", labels, did)
    assert prov["verified"], prov["reasons"]
    assert prov["info"]["Sampled cases"] == len(s) and prov["info"]["Sampled cases without a label"] == 0
    v = validate(res, labels, REVIEW_ID, design=DESIGN_ACCIO, provenance=prov)
    assert "strict_w" in v and "verified" in v["design"]


@pytest.mark.parametrize("tamper", ["other_cohort", "other_policy", "no_design_id", "wrong_design_id",
                                    "unsampled_label"])
def test_unverified_sample_never_weighted(tmp_path, tamper):
    res = big()
    _s, _d, path, key = make_sample(tmp_path, res)
    labels, did = fill_labels(path)
    policy = "exclude_confirmed"
    cur = res
    if tamper == "other_cohort":
        cur = res + [R("new", "Z9", "2025-02-02", "Left MCA aneurysm 7 mm.")]
    elif tamper == "other_policy":
        policy = "include_all"
    elif tamper == "no_design_id":
        did = ""
    elif tamper == "wrong_design_id":
        did = "000000000000"
    elif tamper == "unsampled_label":
        labels = dict(labels, N9=False) if "N9" not in labels else dict(labels, N0=False, N1=False, N2=False,
                                                                       N3=False, N4=False, N5=False, N6=False,
                                                                       N7=False, N8=False, N9=False, M0=True,
                                                                       M1=True, M2=True, M3=True, M4=True,
                                                                       M5=True)
    ok, reasons, info = verify_design(read_design(key), cur, policy, labels, did)
    assert not ok and reasons
    v = validate(cur, labels, REVIEW_ID, policy, DESIGN_ACCIO, {"verified": ok, "reasons": reasons})
    assert "strict_w" not in v and "NOT verified" in v["design"]
    # declaring Accio's design without any provenance check is also unweighted
    v2 = validate(cur, labels, REVIEW_ID, policy, DESIGN_ACCIO)
    assert "strict_w" not in v2


def test_convenience_sample_is_never_weighted():
    res = big()
    v = validate(res, {"M0": True, "N0": False}, "MRN", design="Convenience sample", provenance={"verified": True})
    assert "strict_w" not in v


# --------------------------------------------------------------------------- #
# Mixed MRN / missing-MRN review samples
# --------------------------------------------------------------------------- #
def test_mixed_identifiers_keep_no_mrn_cases(tmp_path):
    res = big()
    s, d, path, key = make_sample(tmp_path, res)
    labels, did = fill_labels(path)
    no_mrn = [k for k in labels if str(k).startswith("(no MRN)")]
    sampled_no_mrn = [r for r in s if "MRN" not in r.meta]
    assert len(no_mrn) == len(sampled_no_mrn) and len(set(no_mrn)) == len(no_mrn)   # each its own unit
    v = validate(res, labels, REVIEW_ID, provenance=provenance(read_design(key), res, "exclude_confirmed",
                                                                labels, did))
    assert v["matched"] == len(s) and v["unmatched labels"] == 0                  # nothing lost
    assert "a report without MRN is its own patient" in v["unit"]
    # MRN matching cannot reach them: they are reported as unmatched, not silently dropped
    v_mrn = validate(res, labels, "MRN")
    assert v_mrn["unmatched labels"] == len(no_mrn)
    assert any("unmatched labels" in w for w in v_mrn["warnings"])


def test_unmatched_sampled_cases_reported(tmp_path):
    res = big()
    s, d, path, key = make_sample(tmp_path, res)
    labels, did = fill_labels(path)
    first = next(iter(labels))
    labels.pop(first)                                  # reviewer skipped one case
    prov = provenance(read_design(key), res, "exclude_confirmed", labels, did)
    assert prov["verified"] and prov["info"]["Sampled cases without a label"] == 1
    v = validate(res, labels, REVIEW_ID, design=DESIGN_ACCIO, provenance=prov)
    assert any("unmatched sampled cases" in w for w in v["warnings"])
    assert "strict_w" not in v and "have no label" in v["weighted_note"]          # 1.8.3: withheld


def test_report_level_review_ids(tmp_path):
    res = big()
    per = {"Likely": 2, "Unlikely": 2}
    s = review_sample(res, per, unit="report")
    d = sampling_design(res, s, per, 2026, "report")
    assert all(x.startswith("R:") for x in d["sampled"])
    v = validate(res, {x: True for x in d["sampled"]}, REVIEW_ID)
    assert v["matched"] == 4
