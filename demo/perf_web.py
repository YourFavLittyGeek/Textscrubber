"""Performance of Accio Web on synthetic cohorts (reports re-used from the synthetic demo, new MRNs and dates).
Measures, through the real API (in-process): upload, analysis (background job), cohort table page, search,
sort, patient detail, timeline, corrected export, results workbook size, and peak memory (RSS).
Usage: python demo/perf_web.py OUT [N ...]   (default N: 100 500 1000 5000 10000; ~3 reports per patient)"""
import io, json, os, random, resource, sys, tempfile, time
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = Path(sys.argv[1]).resolve(); OUT.mkdir(parents=True, exist_ok=True)
SIZES = [int(x) for x in sys.argv[2:]] or [100, 500, 1000, 5000, 10000]
tmp = Path(tempfile.mkdtemp(prefix="accio-perf-"))
os.environ.update(ACCIO_DATA_DIR=str(tmp / "data"), ACCIO_KEYS_DIR=str(tmp / "keys"), HOME=str(tmp), USERPROFILE=str(tmp))
prof_dir = tmp / "Documents" / "Accio" / "profiles"; prof_dir.mkdir(parents=True)
import shutil
shutil.copy(ROOT / "profiles" / "Intracranial aneurysm (example).json", prof_dir)

from openpyxl import Workbook, load_workbook
from fastapi.testclient import TestClient
from accio.web.app import create_app

src = list(load_workbook(ROOT / "demo" / "Accio demo project" / "reports_main.xlsx", read_only=True).active.iter_rows(values_only=True))
texts = [r[4] for r in src[1:] if r[4]]
MAP = {"Report text": "Report text", "MRN": "Patient MRN", "Accession": "Accession No", "Report date": "Exam date", "Exam": "Exam"}


def make(n, path):
    rnd = random.Random(n)
    wb = Workbook(write_only=True); ws = wb.create_sheet("Reports")
    ws.append(["Patient MRN", "Accession No", "Exam date", "Exam", "Report text"])
    acc = 0
    for p in range(n):
        d0 = date(2019, 1, 1) + timedelta(days=rnd.randrange(1500))
        for k in range(rnd.choice((2, 3, 3, 4))):
            acc += 1
            ws.append([f"S{p:06d}", f"A{acc:08d}", (d0 + timedelta(days=200 * k)).isoformat(), "CTA head", rnd.choice(texts)])
    wb.save(path)
    return acc


def rss_mb():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def timed(fn):
    t = time.perf_counter(); r = fn(); return r, time.perf_counter() - t


rows = []
for n in SIZES:
    app = create_app(lambda: 8765)
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    tok = app.state.sessions.new_launch_token()
    c.headers["X-CSRF-Token"] = c.post("/api/session", json={"token": tok}).json()["csrf"]
    c.post("/api/projects", json={"name": f"perf {n}"})
    x = tmp / f"cohort_{n}.xlsx"
    reports = make(n, x)
    data = x.read_bytes()
    up, t_up = timed(lambda: c.post("/api/uploads", files=[("files", (x.name, io.BytesIO(data), "application/octet-stream"))], data={"paths": [x.name]}).json())
    t0 = time.perf_counter()
    jid = c.post("/api/analysis", json={"profile": "Intracranial aneurysm (example).json", "inputs": [
        {"upload_id": up["upload_id"], "input_id": up["inputs"][0]["input_id"], "mapping": MAP}]}).json()["job_id"]
    while True:
        j = c.get(f"/api/jobs/{jid}").json()
        if j["status"] not in ("running", "queued"):
            break
        time.sleep(0.2)
    t_an = time.perf_counter() - t0
    assert j["status"] == "done", j
    page, t_tab1 = timed(lambda: c.get("/api/cohort", params={"limit": 50}).json())     # first build of the view
    _, t_tab = timed(lambda: c.get("/api/cohort", params={"limit": 50, "offset": 100}).json())
    _, t_search = timed(lambda: c.get("/api/cohort", params={"q": "S0000", "limit": 50}).json())
    _, t_sort = timed(lambda: c.get("/api/cohort", params={"sort": "reports", "desc": True, "limit": 50}).json())
    key = page["rows"][0]["key"]
    _, t_pat = timed(lambda: c.get(f"/api/patients/{key}").json())
    _, t_tl = timed(lambda: c.get(f"/api/patients/{key}/timeline").json())
    rk = c.get(f"/api/patients/{key}").json()["reports"][0]
    c.post("/api/corrections", json={"report_key": rk["report_key"], "field": "Classification",
                                     "value": "Unlikely" if rk["classification"] != "Unlikely" else "Likely", "reviewer": "P"})
    _, t_exp = timed(lambda: c.post("/api/corrected/export").json())
    xl = app.state.ws.artifact(j["result"]["artifact"]["id"])["path"]
    row = {"patients": n, "reports": reports, "upload_s": round(t_up, 2), "analysis_s": round(t_an, 1),
           "reports_per_s": round(reports / t_an), "table_first_s": round(t_tab1, 3), "table_page_s": round(t_tab, 3),
           "search_s": round(t_search, 3), "sort_s": round(t_sort, 3), "patient_s": round(t_pat, 3),
           "timeline_s": round(t_tl, 3), "corrected_export_s": round(t_exp, 2),
           "results_xlsx_mb": round(Path(xl).stat().st_size / 1e6, 1), "peak_rss_mb": round(rss_mb())}
    rows.append(row); print(json.dumps(row), flush=True)
    app.state.jobs.shutdown()
(OUT / "perf_web.json").write_text(json.dumps(rows, indent=2))
