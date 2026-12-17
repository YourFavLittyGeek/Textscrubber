"""Duplicates, follow-up over time, de-identification, term suggestions, several profiles (v1.6)."""
from pathlib import Path

from openpyxl import load_workbook

from accio import engine, export, followup
from accio.deid import deidentify, deidentify_result
from accio.suggest import suggest_terms

ROOT = Path(__file__).resolve().parent.parent
ANEURYSM = engine.Profile.load(ROOT / "profiles" / "Intracranial aneurysm (example).json")


def rep(mrn, date, text, row, acc=""):
    meta = {"MRN": mrn, "Report date": date}
    if acc:
        meta["Accession"] = acc
    return (mrn, f"f.xlsx row {row}", text, meta)


def _status(reps):
    return {i: st for i, (st, _k) in followup.find_duplicates(reps).items()}


def test_same_patient_same_date_same_text_is_duplicate():
    reps = [rep("001234", "2021-01-01", "A 5 mm aneurysm.", 2), rep("1234", "2021-01-01", "a 5mm  ANEURYSM", 3)]
    assert _status(reps) == {1: "Exact duplicate (same patient, date and text)"}


def test_same_text_different_date_is_followup_not_duplicate():
    reps = [rep("1", "2021-01-01", "Normal study.", 2), rep("1", "2022-01-01", "Normal study.", 3)]
    st = _status(reps)
    assert st[1].startswith("Same text as another report of this patient on a different date")
    out, removed, _c = followup.apply_duplicates(reps, "remove")
    assert len(out) == 2 and not removed                      # longitudinal report retained


def test_missing_mrn_never_merges_patients():
    reps = [("a", "f row 2", "Normal study.", {}), ("b", "f row 3", "Normal study.", {}),
            ("c", "f row 4", "Normal study.", {"MRN": ""})]
    out, removed, _c = followup.apply_duplicates(reps, "remove")
    assert len(out) == 3 and not removed
    assert all("MRN missing" in r[3]["Duplicate check"] for r in out)
    res = [engine.analyze(r[2], ANEURYSM, r[0], r[1], r[3]) for r in out]
    from accio.research import patient_rollup
    assert len(patient_rollup(res)) == 3                      # three unknown patients, not one
    assert followup.measurement_followup(res, ANEURYSM, policy="exclude_confirmed") == []  # no follow-up without identity


def test_identical_text_in_different_patients_is_only_flagged():
    reps = [rep("1", "2021-01-01", "Normal study.", 2), rep("2", "2021-01-01", "Normal study.", 3)]
    out, removed, _c = followup.apply_duplicates(reps, "remove")
    assert len(out) == 2 and not removed and "different patient" in out[1][3]["Duplicate check"]


def test_same_accession_versions_and_conflicts():
    same = [rep("1", "2022-01-01", "A 6 mm aneurysm.", 4, "A2"),
            rep("1", "2022-01-01", "A 6 mm aneurysm. Addendum: neck 3 mm.", 5, "A2")]
    assert _status(same) == {0: "Earlier version (same accession, same patient)"}
    clash = [rep("1", "2022-01-01", "Text one.", 4, "A9"), rep("2", "2022-01-01", "Text two.", 5, "A9")]
    st = _status(clash)
    assert set(st.values()) == {"Same accession number but different MRN (check)"}
    out, removed, _c = followup.apply_duplicates(clash, "remove")
    assert len(out) == 2 and not removed


def test_identical_files_with_different_names():
    reps = [("a", "a.pdf", "Report text.", {"File SHA-256": "x"}), ("b", "copy of a.pdf", "Report text.",
                                                                    {"File SHA-256": "x"})]
    out, removed, _c = followup.apply_duplicates(reps, "remove")
    assert [r[1] for r in out] == ["a.pdf"] and removed[0][2] == "Identical file"


def test_contained_same_day_and_mark_mode_keeps_everything():
    reps = [rep("777", "2022-01-01", "Normal.", 6), rep("777", "2022-01-01", "Normal. No aneurysm.", 7)]
    assert _status(reps) == {0: "Earlier version (same patient and date, text contained in a later version)"}
    out, removed, _c = followup.apply_duplicates(reps)        # default is mark: nothing removed
    assert len(out) == 2 and not removed and out[0][3]["Duplicate"].startswith("Earlier version")
    assert followup.apply_duplicates(reps, "keep")[0] == reps


def test_duplicate_detection_is_reproducible():
    reps = [rep(str(i % 3), f"2021-0{1 + i % 2}-01", "Normal." if i % 2 else "Aneurysm 4 mm.", i) for i in range(12)]
    assert followup.find_duplicates(reps) == followup.find_duplicates(list(reps))


def test_trend_rules():
    assert followup.trend([5, 5.2, 5.3], 0.5) == "Stable"
    assert followup.trend([5, 6, 8], 0.5) == "Increased"
    assert followup.trend([8, 6], 0.5) == "Decreased"
    assert followup.trend([5, 8, 5], 0.5) == "Fluctuating"
    assert followup.trend([7], 0.5) == "Single measurement"


def _series():
    texts = [("0042", "2020-01-10", "IMPRESSION: 4 mm aneurysm at the MCA bifurcation."),
             ("42", "15/01/2022", "IMPRESSION: The aneurysm has increased, now 7 mm."),
             ("0042", "2021-01-10", "IMPRESSION: 5 mm aneurysm, slightly larger."),
             ("9", "2020-01-01", "6 mm aneurysm."), ("9", "2023-01-01", "Aneurysm 6.2 mm, stable."),
             ("5", "2020-01-01", "Fusiform aneurysm."), ("5", "2021-01-01", "No aneurysm. Normal.")]
    return [engine.analyze(t, ANEURYSM, m, f"s{i}", {"MRN": m, "Report date": d})
            for i, (m, d, t) in enumerate(texts)]


def test_measurement_followup_generic():
    rows = {(d["MRN"], d["Measurement"]): d for d in followup.measurement_followup(_series(), ANEURYSM, policy="exclude_confirmed")}
    a = rows[("0042", "Largest aneurysm size (mm)")]
    assert (a["First value"], a["Last value"], a["Change"], a["Trend"]) == (4, 7, 3, "Increased")
    assert a["Reports measured"] == 3 and a["Months between"] == 24.2 and a["Change per year"] == 1.49
    assert a["Values in date order"].startswith("4 (2020-01-10) → 5 (2021-01-10) → 7 (15/01/2022)")
    assert rows[("9", "Largest aneurysm size (mm)")]["Trend"] == "Stable"


def test_finding_followup_and_paths():
    rows = {d["MRN"]: d for d in followup.finding_followup(_series(), ANEURYSM, policy="exclude_confirmed") if d["Concept"] == "Aneurysm"}
    assert rows["5"]["Status"] == "Resolved" and rows["0042"]["Status"] == "Persistent"
    assert "increased ×1" in rows["0042"]["Change words used"]
    assert followup.class_paths(_series(), policy="exclude_confirmed")["5"] == "Likely → Unlikely"


def test_export_has_followup_and_study_summary(tmp_path):
    res = _series()
    res[0].others = {"Other": {"class": "Possible", "score": 2}}
    out = tmp_path / "f.xlsx"
    export.export(res, ANEURYSM, out, removed=[("f row 9", {"MRN": "1"}, "Exact duplicate", "f row 2")],
                  flow={"rows": 10, "empty": 2}, deid=True)
    wb = load_workbook(out)
    for name in ("Study summary", "Follow-up", "Follow-up findings", "Timeline", "Duplicates removed",
                 "Profiles compared"):
        assert name in wb.sheetnames, name
    fu = wb["Follow-up"]
    head = [c.value for c in fu[1]]
    assert "Trend" in head and fu.cell(2, head.index("Trend") + 1).value == "Increased"
    pats = {r[0].value: r for r in wb["Patients"].iter_rows(min_row=2)}
    assert len(pats) == 3                                  # "0042" and "42" are one patient
    flow = [r[0].value for r in wb["Study summary"].iter_rows() if r and r[0].value]
    assert "  − duplicate reports removed" in flow and "Patients with 2 or more reports" in flow
    rh = [c.value for c in wb["Results"][1]]
    assert "Other: class" in rh


def test_deidentify_keeps_highlights_aligned():
    t = "Patient name: John Smith. Seen 12/03/2021 by Dr. Jane O'Neil, 020 7946 0958. A 6 mm aneurysm."
    clean, _ = deidentify(t)
    assert "900123" not in deidentify("Dr Patel 07700 900123.")[0]
    assert "John" not in clean and "O'Neil" not in clean and "12/03/2021" not in clean and "7946" not in clean
    assert "6 mm aneurysm" in clean
    d = deidentify_result(engine.analyze(t, ANEURYSM))
    assert all(d.text[h.start:h.end].lower() == h.term.lower() for h in d.hits) and d.hits


def test_counts_and_sections_off():
    p = engine.Profile.from_dict({"name": "n", "sections": False,
                                  "concepts": [{"name": "MB", "weight": 1, "terms": ["microbleed*"]}],
                                  "measurements": [{"name": "MB count", "near": ["microbleed*"]}]})
    assert engine.analyze("There are two new microbleeds.", p).measures == {"MB count": 2}
    assert engine.analyze("A 6 mm microbleed.", p).measures == {}
    assert engine.analyze("Patient aged 64 with microbleeds.", p).measures == {}
    r = engine.analyze("CLINICAL HISTORY: microbleeds?", p)
    assert r.hits[0].section == "findings" and engine.Profile.from_dict(p.to_dict()).sections is False


def test_suggest_terms():
    pos = ["Lobar microbleeds with vasogenic oedema.", "Vasogenic oedema and sulcal effusion.",
           "Leptomeningeal enhancement, vasogenic oedema."] * 2
    neg = ["Normal MRI brain.", "Chronic infarct.", "Normal study."] * 2
    good, against = suggest_terms(pos, neg, existing=["microbleed*"], min_docs=2)
    assert good[0]["term"] == "vasogenic oedema" and not any("microbleed" in d["term"] for d in good)
    assert any(d["term"] == "normal" for d in against)


def test_previous_values_are_not_current():
    g = engine.Profile.load(ROOT / "profiles" / "Glioma follow-up (example).json")
    assert engine.analyze("Tumour decreased from 25 mm to 20 mm.", g).measures["Tumour size (mm)"] == 20
    assert engine.analyze("Tumour now 20 mm (previously 25 mm).", g).measures["Tumour size (mm)"] == 20


def test_all_bundled_profiles_load():
    names = [engine.Profile.load(p).name for p in sorted((ROOT / "profiles").glob("*.json"))]
    assert len(names) >= 6 and len(set(names)) == len(names)


SIZE = "Largest aneurysm size (mm)"


def _locs(text):
    return {k.split(" @ ")[1]: v for k, v in engine.analyze(text, ANEURYSM).measures.items() if " @ " in k}


def test_each_aneurysm_found_by_location_and_side():
    assert _locs("6 x 4 mm aneurysm at the left MCA bifurcation. Small 3 mm ACOM aneurysm.") == \
        {"Left MCA": 6, "ACOM": 3}
    assert _locs("Aneurysm at the MCA bifurcation on the right, 7 mm. L ICA ophthalmic segment aneurysm 2 mm.") == \
        {"Right MCA": 7, "Left ICA": 2}
    assert _locs("There is an aneurysm of the right PCOM. It measures 5 mm.") == {"Right PCOM": 5}
    assert _locs("Right MCA aneurysm 5 mm and left MCA aneurysm 3 mm.") == {"Right MCA": 5, "Left MCA": 3}
    assert _locs("Basilar tip aneurysm measuring 1.2 cm.") == {"Basilar tip": 12}
    assert _locs("The aneurysm is now 8 mm (previously 6 mm).") == {"location not stated": 8}


def test_followup_one_row_per_aneurysm():
    texts = [("2020-01-01", "Right MCA aneurysm 5 mm. ACOM aneurysm 3 mm."),
             ("2021-01-01", "The right MCA aneurysm now 7 mm. ACOM aneurysm stable at 3 mm."),
             ("2022-01-01", "Right MCA aneurysm 8 mm, ACOM aneurysm 3 mm and a new left PCOM aneurysm 2 mm.")]
    res = [engine.analyze(t, ANEURYSM, "1", f"s{i}", {"MRN": "1", "Report date": d})
           for i, (d, t) in enumerate(texts)]
    rows = {d["Location"]: d for d in followup.measurement_followup(res, ANEURYSM, policy="exclude_confirmed") if d["Measurement"] == SIZE}
    assert set(rows) == {"Right MCA", "ACOM", "Left PCOM"}
    assert (rows["Right MCA"]["First value"], rows["Right MCA"]["Last value"], rows["Right MCA"]["Trend"]) == \
        (5, 8, "Increased")
    assert rows["ACOM"]["Trend"] == "Stable"
    assert rows["Left PCOM"]["New after first report"] == "yes"


def test_report_without_location_joins_the_only_aneurysm():
    texts = [("2020-01-01", "Left MCA aneurysm 4 mm."), ("2021-06-01", "The aneurysm has grown, now 6 mm."),
             ("2022-06-01", "MCA aneurysm 7 mm.")]
    res = [engine.analyze(t, ANEURYSM, "1", f"s{i}", {"MRN": "1", "Report date": d})
           for i, (d, t) in enumerate(texts)]
    rows = [d for d in followup.measurement_followup(res, ANEURYSM, policy="exclude_confirmed") if d["Measurement"] == SIZE]
    assert len(rows) == 1 and rows[0]["Location"] == "Left MCA"
    assert rows[0]["Values in date order"].startswith("4 (2020-01-01) → 6 (2021-06-01) → 7")
    assert "without a location" in rows[0]["Note"] and "without a side" in rows[0]["Note"]


def test_list_style_and_other_findings_with_sizes():
    assert _locs("Aneurysms: right MCA 6 mm; ACOM 3 mm; basilar tip 4 mm.") == \
        {"Right MCA": 6, "ACOM": 3, "Basilar tip": 4}
    assert _locs("Old left MCA infarct 20 mm and a 3 mm ACOM aneurysm.") == {"ACOM": 3}
    assert _locs("Right MCA aneurysm 8 mm, ACOM aneurysm 3 mm and a new left PCOM aneurysm 2 mm.") == \
        {"Right MCA": 8, "ACOM": 3, "Left PCOM": 2}
