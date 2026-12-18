"""1.9 functional fixes found by the end-to-end run on the synthetic demo project (demo/e2e_workflow.py)."""
import os
from pathlib import Path

import pytest

from accio.ingest import date_from_name, read_folder
from accio.pipeline import prepare_reports, run_summary


def _folder(tmp_path):
    (tmp_path / "D1").mkdir()
    (tmp_path / "D2").mkdir()
    (tmp_path / "D1" / "2023-05-01 CTA.txt").write_text("FINDINGS: aneurysm 5 mm.", encoding="utf-8")
    (tmp_path / "D1" / "20240102 CTA.txt").write_text("FINDINGS: aneurysm 6 mm.", encoding="utf-8")
    (tmp_path / "D2" / "03-04-2023 CTA.txt").write_text("FINDINGS: no aneurysm.", encoding="utf-8")
    (tmp_path / "loose.txt").write_text("FINDINGS: no aneurysm.", encoding="utf-8")
    (tmp_path / "D2" / "broken.pdf").write_bytes(b"%PDF-1.4 not a pdf")
    return tmp_path


def test_date_from_name_reads_only_unambiguous_dates():
    assert date_from_name("2023-05-01 CTA head") == "2023-05-01"
    assert date_from_name("20240102_mra") == "2024-01-02"
    assert date_from_name("03-04-2023 CTA") == ""          # day/month order unknown: never guessed
    assert date_from_name("2021-02-31 CTA") == ""          # impossible date
    assert date_from_name("report 2023-05-01") == ""       # only at the start of the name
    assert date_from_name("copy of 2023-05-01 x") == ""


def test_folder_patients_only_when_confirmed(tmp_path):
    f = _folder(tmp_path)
    off = {r[1]: r[3] for r in read_folder(f)}
    assert not any(m.get("MRN") for m in off.values())     # unchanged default: no identity invented
    on = {r[1].replace("\\", "/"): r[3] for r in read_folder(f, patient_folders=True)}
    assert on["D1/2023-05-01 CTA.txt"]["MRN"] == "D1" and on["D1/2023-05-01 CTA.txt"]["Report date"] == "2023-05-01"
    assert on["D1/20240102 CTA.txt"]["Report date"] == "2024-01-02"
    assert "Report date" not in on["D2/03-04-2023 CTA.txt"]
    assert "MRN" not in on["loose.txt"]                    # a file outside a patient folder has no patient


def test_prepare_reports_states_patient_source(tmp_path):
    f = _folder(tmp_path)
    p = prepare_reports(str(f), False, patient_folders=True)
    assert "3 of 4" in p.info["Patient identity (folder input)"]
    assert p.problems and p.problems[0]["File"].endswith("broken.pdf")
    p0 = prepare_reports(str(f), False)
    assert p0.info["Patient identity (folder input)"].startswith("none")


def test_run_summary_lists_failures_and_checks(tmp_path):
    from accio.engine import Profile, analyze_many
    f = _folder(tmp_path)
    prep = prepare_reports(str(f), False, patient_folders=True)
    prof = Profile.load(Path(__file__).resolve().parents[1] / "profiles" / "Intracranial aneurysm (example).json")
    res = analyze_many(prep.reports, prof)
    lines = run_summary(res, {"rows": 5, "empty": 0}, prep.problems, [])
    text = "\n".join(lines)
    assert "FAILED" in text and "1 documents could not be read" in " ".join(text.split())
    analysed = next(x for x in lines if x.startswith("ANALYSED"))
    assert "reports · 2 patients" in analysed and " 4 " in analysed
    assert "without an MRN" in text and "without a date" in text


def test_review_export_disk_failure_is_reported_not_raised(tmp_path, monkeypatch):
    """A disk error while the export journal is written (found by the e2e run) used to escape as a raw OSError
    with no message to the user. It must be undone and reported as ReviewExportError, leaving nothing behind."""
    from test_integrity_186 import POL, cohort, design_for
    from accio import export as ex, transact
    res = cohort()
    s, d = design_for(res, ["a1", "b1", "c1"])
    real = transact.os.replace
    n = {"i": 0}

    def flaky(a, b):
        n["i"] += 1
        if n["i"] == 2:
            raise OSError("disk failure")
        return real(a, b)

    monkeypatch.setattr(transact.os, "replace", flaky)
    with pytest.raises(ex.ReviewExportError) as e:
        ex.export_review(s, os.path.join(tmp_path, "R.xlsx"), d, res, POL, reviewers=["A", "B"],
                         privacy_review={"decisions": {}, "acknowledged_by": "t"}, deid=False)
    assert "undone" in str(e.value) or "nothing was published" in str(e.value)
    monkeypatch.setattr(transact.os, "replace", real)
    assert not list(Path(tmp_path).glob("R*"))
    assert not transact.list_incomplete()


def _real_app(tmp_path, monkeypatch):
    tk = pytest.importorskip("tkinter")
    try:
        tk.Tk().destroy()
    except tk.TclError:
        pytest.skip("no display")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    from accio import gui as g
    msgs = []
    for n in ("showerror", "showinfo", "showwarning"):
        monkeypatch.setattr(g.messagebox, n, lambda *a, n=n, **k: msgs.append((n, a)))
    monkeypatch.setattr(g.messagebox, "askyesno", lambda *a, **k: True)
    app = g.AccioApp()
    app.update()
    return g, app, msgs


def test_gui_is_organised_around_the_workflow(tmp_path, monkeypatch):
    g, app, _m = _real_app(tmp_path, monkeypatch)
    try:
        assert list(app.pages) == ["Projects", "Import & Process", "Explore Cohort", "Research & Validation",
                                   "Export & Reports", "Test a profile"]
        assert app.current_page == "Import & Process"
        for name in app.pages:
            app.show_page(name)
            app.update()
    finally:
        app.destroy()


def test_project_save_reopen_keeps_run_details(tmp_path, monkeypatch):
    g, app, msgs = _real_app(tmp_path, monkeypatch)
    try:
        from accio.engine import analyze
        prof = app.current_profile()
        res = [analyze("FINDINGS: 5 mm aneurysm.", prof, "r1", "x.xlsx row 2", {"MRN": "M1",
                                                                                  "Report date": "2023-01-01"})]
        app.run_info = {"Duplicate policy (research analyses)": "include_all"}
        app.run_summary_lines = ["READ 1", "ANALYSED 1"]
        app._done(res, None, 0)
        p = tmp_path / "study.accio"
        monkeypatch.setattr(g.filedialog, "asksaveasfilename", lambda **k: str(p))
        app.save_project()                        # first save asks where
        assert p.exists() and app.project_path == str(p)
        monkeypatch.setattr(g.filedialog, "asksaveasfilename", lambda **k: pytest.fail("asked again"))
        app.save_project()                        # then saves in place
        app.new_project()
        assert app.results == [] and app.project_path is None and not app.__dict__.get("run_info")
        app.open_project(str(p))
        assert len(app.results) == 1 and app.project_path == str(p)
        assert app._policy() == "include_all"     # the research policy travels with the project
        assert "ANALYSED 1" in app.run_summary.get("1.0", "end")
        assert "study.accio" in app.proj_info.cget("text")
    finally:
        app.destroy()
