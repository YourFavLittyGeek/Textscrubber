"""1.10 Accio Web API: session and request security, uploads, the full analysis -> cohort -> timeline ->
corrections -> research workflow through the real FastAPI app (in-process, no network). Synthetic data only."""
import io
import shutil
import time
from pathlib import Path

import pytest

fastapi = pytest.importorskip("fastapi", reason="web dependencies not installed")
from fastapi.testclient import TestClient  # noqa: E402

DEMO = Path(__file__).resolve().parents[1] / "demo" / "Accio demo project"
PROFILE = "Intracranial aneurysm (example).json"
MAPPING = {"Report text": "Report text", "MRN": "Patient MRN", "Accession": "Accession No",
           "Report date": "Exam date", "Exam": "Exam"}
BASE = "http://127.0.0.1:8765"


@pytest.fixture()
def web(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    from accio.web.app import create_app
    app = create_app(lambda: 8765)
    c = TestClient(app, base_url=BASE)
    tok = app.state.sessions.new_launch_token()
    r = c.post("/api/session", json={"token": tok})
    assert r.status_code == 200
    c.headers["X-CSRF-Token"] = r.json()["csrf"]
    c.app_ref = app
    yield c
    app.state.jobs.shutdown()


def wait(c, jid, timeout=120):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = c.get(f"/api/jobs/{jid}").json()
        if j["status"] not in ("running", "queued"):
            return j
        time.sleep(0.2)
    raise AssertionError("job did not finish")


def upload(c, files):
    """files: [(relative path, bytes)]"""
    data = [("files", (Path(p).name, io.BytesIO(b), "application/octet-stream")) for p, b in files]
    r = c.post("/api/uploads", files=data, data={"paths": [p for p, _b in files]})
    return r


def analysed(c, name="Demo"):
    assert c.post("/api/projects", json={"name": name}).status_code == 200
    up = upload(c, [("reports_main.xlsx", (DEMO / "reports_main.xlsx").read_bytes())]).json()
    inp = up["inputs"][0]
    r = c.post("/api/analysis", json={"profile": PROFILE, "inputs": [
        {"upload_id": up["upload_id"], "input_id": inp["input_id"], "mapping": MAPPING}]})
    assert r.status_code == 200, r.text
    j = wait(c, r.json()["job_id"])
    assert j["status"] == "done", j
    return j


# --------------------------------------------------------------------------- security
def test_health_is_public_but_api_needs_a_session(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    from accio.web.app import create_app
    c = TestClient(create_app(lambda: 8765), base_url=BASE)
    assert c.get("/api/health").json()["app"] == "accio-web"
    assert c.get("/api/projects").status_code == 401


def test_launch_token_is_one_time(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    from accio.web.app import create_app
    app = create_app(lambda: 8765)
    c = TestClient(app, base_url=BASE)
    tok = app.state.sessions.new_launch_token()
    assert c.post("/api/session", json={"token": tok}).status_code == 200
    assert c.post("/api/session", json={"token": tok}).status_code == 401
    assert c.post("/api/session", json={"token": "guess"}).status_code == 401


def test_session_cookie_is_httponly_and_strict(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    from accio.web.app import create_app
    app = create_app(lambda: 8765)
    c = TestClient(app, base_url=BASE)
    r = c.post("/api/session", json={"token": app.state.sessions.new_launch_token()})
    sc = r.headers["set-cookie"].lower()
    assert "httponly" in sc and "samesite=strict" in sc


@pytest.mark.parametrize("host", ["evil.example:8765", "127.0.0.1:9999", "192.168.1.5:8765", "localhost.evil:8765"])
def test_wrong_host_refused(web, host):
    assert web.get("/api/projects", headers={"host": host}).status_code == 421


def test_cross_origin_refused(web):
    r = web.post("/api/projects", json={"name": "x"}, headers={"origin": "http://evil.example"})
    assert r.status_code == 403
    r = web.get("/api/projects", headers={"origin": "http://localhost:9999"})
    assert r.status_code == 403
    assert web.get("/api/projects", headers={"origin": BASE}).status_code == 200


def test_csrf_required_for_changes(web):
    h = dict(web.headers)
    del web.headers["X-CSRF-Token"]
    assert web.post("/api/projects", json={"name": "x"}).status_code == 403
    assert web.post("/api/projects", json={"name": "x"}, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    web.headers.update(h)
    assert web.post("/api/projects", json={"name": "x"}).status_code == 200


def test_security_headers(web):
    r = web.get("/api/projects")
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY" and r.headers["cache-control"] == "no-store"


def test_body_size_limit(web):
    r = web.post("/api/projects", content=b"{" + b" " * (3 * 1024 * 1024) + b"}",
                 headers={"content-type": "application/json"})
    assert r.status_code == 413


def test_session_end(web):
    assert web.post("/api/session/end").status_code == 200
    assert web.get("/api/projects").status_code == 401


# --------------------------------------------------------------------------- uploads
@pytest.mark.parametrize("path", ["../evil.xlsx", "/etc/passwd.csv", "C:/x/evil.csv", "a/../../b.csv"])
def test_path_traversal_refused(web, path):
    r = upload(web, [(path, b"a,b\n1,2\n")])
    assert r.status_code == 400 and r.json()["code"] == "upload"


def test_wrong_type_and_fake_content_refused(web):
    assert upload(web, [("x.exe", b"MZ")]).status_code == 400
    assert upload(web, [("x.xlsx", b"not a zip")]).status_code == 400
    assert upload(web, [("x.pdf", b"hello")]).status_code == 400


def test_folder_upload_groups_inputs(web):
    r = upload(web, [("caseA/r1.txt", b"Aneurysm of the left MCA, 5 mm."), ("caseA/r2.txt", b"No aneurysm."),
                     ("table.csv", b"MRN,Report\n1,No aneurysm\n")])
    assert r.status_code == 200
    kinds = sorted(i["kind"] for i in r.json()["inputs"])
    assert kinds == ["folder", "table"]


def test_preview_guesses_mapping(web):
    up = upload(web, [("reports_main.xlsx", (DEMO / "reports_main.xlsx").read_bytes())]).json()
    r = web.get(f"/api/uploads/{up['upload_id']}/preview", params={"input_id": up["inputs"][0]["input_id"]})
    g = r.json()["guess"]
    assert g["MRN"] == "Patient MRN" and g["Report text"] == "Report text"


def test_unknown_upload_and_input(web):
    assert web.get("/api/uploads/nope/preview", params={"input_id": "t:x.xlsx"}).status_code == 400


# --------------------------------------------------------------------------- workflow
def test_analysis_cohort_timeline_corrections(web):
    j = analysed(web)
    assert j["result"]["reports"] > 250
    proj = web.get("/api/project").json()
    assert proj["reports"] == j["result"]["reports"] and proj["patients"] > 90
    t = web.get("/api/cohort", params={"limit": 500}).json()
    assert t["total"] == proj["patients"] and sum(t["counts"].values()) <= t["total"]
    assert all("D1" in r["mrn"] or r["unresolved"] for r in t["rows"])
    likely = web.get("/api/cohort", params={"cls": "Likely"}).json()
    assert all(r["classification"] == "Likely" for r in likely["rows"])
    search = web.get("/api/cohort", params={"q": t["rows"][0]["mrn"]}).json()
    assert search["total"] >= 1
    multi = next(r for r in t["rows"] if r["reports"] >= 4 and not r["unresolved"])
    assert multi["mrn"] not in multi["key"]               # opaque key: no MRN in URLs
    p = web.get(f"/api/patients/{multi['key']}").json()
    assert len(p["reports"]) == multi["reports"] and p["reports"][0]["hits"] is not None
    tl = web.get(f"/api/patients/{multi['key']}/timeline").json()
    assert tl["series"] and "not independently validated" in tl["growth_note"]
    assert all(s["trend"] in ("Increased", "Decreased", "Stable", "Fluctuating", "Single measurement")
               for s in tl["series"])
    rep = p["reports"][0]
    c = web.post("/api/corrections", json={"report_key": rep["report_key"], "field": "Classification",
                                            "value": "Possible" if rep["classification"] != "Possible" else "Likely",
                                            "reviewer": "Dr Test", "reason": "synthetic"})
    assert c.status_code == 200, c.text
    cor = c.json()
    assert cor["original"] == rep["classification"] and cor["reviewer"] == "Dr Test" and cor["project_id"]
    p2 = web.get(f"/api/patients/{multi['key']}").json()
    assert p2["reports"][0]["classification"] == rep["classification"]      # original never overwritten
    view = web.get("/api/corrected").json()
    assert view["total"] == 1 and view["rows"][0]["fields"]["Classification"]["corrected"] == cor["corrected"]
    assert web.post("/api/corrections", json={"report_key": rep["report_key"], "field": "Classification",
                                               "value": "Likely", "reviewer": ""}).status_code == 400
    w = web.post(f"/api/corrections/{cor['id']}/withdraw", json={"reviewer": "Dr Test"})
    assert w.status_code == 200
    assert web.get("/api/corrected").json()["total"] == 0
    assert web.get("/api/corrections").json()["corrections"][0]["id"] == cor["id"]   # history kept
    art = web.post("/api/corrected/export").json()
    assert web.get(f"/api/artifacts/{art['id']}").status_code == 200


def test_project_save_reopen_and_backups(web):
    analysed(web, "Reopen me")
    pid = web.get("/api/project").json()["id"]
    web.post("/api/project/rename", json={"name": "Renamed"})
    assert web.post("/api/project/close").status_code == 200
    lst = web.get("/api/projects").json()["projects"]
    assert lst[0]["name"] == "Renamed"
    o = web.post(f"/api/projects/{pid}/open").json()
    assert o["name"] == "Renamed" and o["reports"] > 250
    assert web.get("/api/project/backups").json()["backups"]


def test_import_19_project(web, tmp_path):
    """A project saved by the 1.9 format (no format_version, no sections) opens unchanged."""
    import gzip
    import json
    from accio.engine import Profile, analyze
    prof = Profile.load(Path(__file__).resolve().parents[1] / "profiles" / PROFILE)
    r = analyze("Saccular aneurysm of the left MCA, 6 mm.", prof, report_id="r1", source="r1",
                meta={"MRN": "M1", "Report date": "2024-01-01"})
    from dataclasses import asdict
    f = tmp_path / "old.accio"
    with gzip.open(f, "wt", encoding="utf-8") as fh:
        json.dump({"accio_version": "1.9.0", "saved": "2025-01-01 00:00:00", "profile": prof.to_dict(),
                   "run_info": {}, "results": [asdict(r)]}, fh)
    up = upload(web, [("old.accio", f.read_bytes())]).json()
    o = web.post("/api/projects/import", json={"upload_id": up["upload_id"], "input_id": up["inputs"][0]["input_id"]})
    assert o.status_code == 200, o.text
    assert o.json()["reports"] == 1 and o.json()["opened_from_format"] == 1


def test_analysis_cancel(web):
    web.post("/api/projects", json={"name": "C"})
    up = upload(web, [("reports_main.xlsx", (DEMO / "reports_main.xlsx").read_bytes())]).json()
    from accio.web import jobs as J
    real = J.Jobs.start

    def slow_start(self, kind, pid, fn):
        def wrapped(progress, stage, cancelled):
            def p(i, n):
                time.sleep(0.01)
                progress(i, n)
            return fn(p, stage, cancelled)
        return real(self, kind, pid, wrapped)
    J.Jobs.start = slow_start
    try:
        r = web.post("/api/analysis", json={"profile": PROFILE, "inputs": [
            {"upload_id": up["upload_id"], "input_id": up["inputs"][0]["input_id"], "mapping": MAPPING}]})
        jid = r.json()["job_id"]
        web.post(f"/api/jobs/{jid}/cancel")
        j = wait(web, jid)
    finally:
        J.Jobs.start = real
    assert j["status"] in ("cancelled", "done")
    if j["status"] == "cancelled":
        assert web.get("/api/project").json()["reports"] == 0      # nothing kept


def test_interrupted_job_marked_on_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    from accio.web.storage import State
    s = State()
    s.x("INSERT INTO jobs (id, kind, status, created, updated) VALUES ('j1','analysis','running',0,0)")
    from accio.web.app import create_app
    app = create_app(lambda: 8765)
    assert app.state.interrupted_at_start == 1
    assert State().q("SELECT status FROM jobs WHERE id='j1'")[0]["status"] == "interrupted"


def test_multi_input_with_cross_source_duplicate(web):
    web.post("/api/projects", json={"name": "Multi"})
    main = (DEMO / "reports_main.xlsx").read_bytes()
    up = upload(web, [("reports_main.xlsx", main), ("copy/reports_main_copy.xlsx", main)]).json()
    t = next(i for i in up["inputs"] if i["kind"] == "table")
    up2 = upload(web, [("second.xlsx", main)]).json()
    r = web.post("/api/analysis", json={"profile": PROFILE, "inputs": [
        {"upload_id": up["upload_id"], "input_id": t["input_id"], "mapping": MAPPING, "label": "Hospital A"},
        {"upload_id": up2["upload_id"], "input_id": up2["inputs"][0]["input_id"], "mapping": MAPPING,
         "label": "Hospital B"}], "options": {"dups": "Mark"}})
    j = wait(web, r.json()["job_id"])
    assert j["status"] == "done", j
    proj = web.get("/api/project").json()
    assert [s["label"] for s in proj["sources"]] == ["Hospital A", "Hospital B"]
    rows = web.get("/api/cohort", params={"limit": 500}).json()["rows"]
    assert any(set(r["sources"]) == {"Hospital A", "Hospital B"} for r in rows)
    assert sum(r["duplicates"] for r in rows) >= proj["reports"] // 2     # every report of B duplicates A


def test_profile_test_and_profiles(web):
    ps = web.get("/api/profiles").json()["profiles"]
    assert any(p["file"] == PROFILE for p in ps)
    r = web.post("/api/profile-test", json={"profile": PROFILE, "text": "Saccular aneurysm of the left MCA, 6 mm."})
    assert r.json()["classification"] in ("Likely", "Possible") and r.json()["hits"]
    assert web.get("/api/profiles/..%2F..%2Fsecret.json").status_code == 404


def test_settings_validation(web):
    assert web.put("/api/settings", json={"stable_pct": 500}).status_code == 400
    assert web.put("/api/settings", json={"stable_pct": 15}).json()["stable_pct"] == 15


def test_diagnostics_has_no_patient_data(web):
    analysed(web)
    d = web.get("/api/diagnostics").json()
    txt = str(d)
    assert "D1001" not in txt and d["version"] and d["frontend_built"] in (True, False)


def test_errors_do_not_leak(web):
    r = web.get("/api/patients/nonexistent")
    assert r.status_code == 400          # no project yet
    analysed(web)
    r = web.get("/api/patients/nonexistent")
    assert r.status_code == 404 and "D1" not in r.text


def test_unknown_artifact_404(web):
    assert web.get("/api/artifacts/abc").status_code == 404
    assert web.get("/api/artifacts/..%2F..%2Fetc%2Fpasswd").status_code == 404


@pytest.mark.parametrize("path", ["/..%2Fapp.py", "/%2e%2e/%2e%2e/accio/web/app.py", "/../../pyproject.toml"])
def test_static_route_never_serves_outside_frontend(web, path):
    r = web.get(path)
    assert "def create_app" not in r.text and "import" not in r.text[:200]
