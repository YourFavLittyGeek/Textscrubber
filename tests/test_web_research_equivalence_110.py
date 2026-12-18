"""1.10: the complete research workflow through the web API, and desktop/web equivalence.

Desktop side: the real desktop worker (AccioApp._worker) and the same service transitions the desktop handlers call.
Web side: the HTTP API. Same synthetic inputs, same options, same sampling seed -> the outputs must be identical
(classification, scores, measurements, duplicates, sample, weights, reviewer metrics, adjudication, reference,
learned profile, Excel results). Synthetic data only."""
import json
import re
import types
from pathlib import Path

import pytest

pytest.importorskip("fastapi", reason="web dependencies not installed")
pytest.importorskip("tkinter", reason="the desktop side needs tkinter")
from openpyxl import load_workbook  # noqa: E402

from test_web_api_110 import DEMO, MAPPING, PROFILE, upload, wait, web  # noqa: E402,F401

STAMP = re.compile(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2})?")
RUN_INFO_VARIES = {"Run date", "Output file", "Elapsed", "Run time"}


def _download(c, art):
    r = c.get(f"/api/artifacts/{art['id']}")
    assert r.status_code == 200, r.text
    return r.content


def _fill(src: bytes, dst: Path, answer):
    """A reviewer's copy: label column by Review ID via answer(code) -> 1 / 0 / 'I' / None."""
    dst.write_bytes(src)
    wb = load_workbook(dst)
    ws = wb["Patient labels"]
    h = [c.value for c in ws[1]]
    li = h.index(next(x for x in h if str(x).startswith("Patient-level")))
    ii = h.index("Review ID")
    for row in ws.iter_rows(min_row=2):
        if row[ii].value:
            row[li].value = answer(str(row[ii].value))
    wb.save(dst)
    return dst


def r1_answer(code):
    n = int(code.split("-")[1])
    return 1 if n % 3 == 0 else (0 if n % 3 == 1 else ("I" if n % 7 == 0 else 1))


def r2_answer(code):
    n = int(code.split("-")[1])
    a = r1_answer(code)
    return (0 if a == 1 else 1) if n % 5 == 0 else a          # disagree on every 5th unit


def _fill_adjudication(src: bytes, dst: Path):
    dst.write_bytes(src)
    wb = load_workbook(dst)
    ws = wb["Adjudication"]
    h = [c.value for c in ws[1]]
    for row in ws.iter_rows(min_row=2):
        if not row[0].value:
            continue
        row[h.index("Adjudication status")].value = "adjudicated"
        row[h.index("Final adjudicated label (1 / 0 / I)")].value = 1
        row[h.index("Reason for the final label")].value = "synthetic consensus"
        row[h.index("Adjudicator")].value = "Adj"
        row[h.index("Date adjudicated")].value = "2026-12-01"
    wb.save(dst)
    return dst


def _desktop_run(tmp_path):
    """The desktop app's own worker, with a stub window (no display needed for the analysis itself)."""
    from accio import gui
    from accio.engine import Profile
    from accio.appdirs import profiles_dir
    prof = Profile.load(str(profiles_dir() / PROFILE))
    got = {}
    stub = types.SimpleNamespace(_ui=lambda fn, *a: fn(*a), _progress=lambda i, n: None,
                                 _done=lambda results, out, secs: got.update(results=results, out=out),
                                 _failed=lambda e: got.update(error=e),
                                 status=types.SimpleNamespace(configure=lambda **k: None))
    out = tmp_path / "desktop.xlsx"
    gui.AccioApp._worker(stub, prof, True, str(DEMO / "reports_main.xlsx"), str(out), dict(MAPPING), None, False,
                         dict(gui.RUN_DEFAULTS), [])
    assert "error" not in got, got.get("error")
    return prof, got["results"], stub.run_info, out


def _sheet_values(path, skip_sheets=("About", "Run information")):
    wb = load_workbook(path, read_only=True)
    out = {}
    for ws in wb.worksheets:
        if ws.title in skip_sheets:
            continue
        # the time a workbook was written ("Generated 2026-12-18 13:07", Run date) differs between the two runs
        out[ws.title] = [tuple(STAMP.sub("<time>", v) if isinstance(v, str) else v for v in r)
                         for r in ws.iter_rows(values_only=True)]
    wb.close()
    return out


def test_research_workflow_and_desktop_web_equivalence(web, tmp_path):     # noqa: F811
    from accio import services
    c = web
    # ---------------------------------------------------------------- analysis, both sides
    assert c.post("/api/projects", json={"name": "Equivalence"}).status_code == 200
    up = upload(c, [("reports_main.xlsx", (DEMO / "reports_main.xlsx").read_bytes())]).json()
    r = c.post("/api/analysis", json={"profile": PROFILE, "inputs": [
        {"upload_id": up["upload_id"], "input_id": up["inputs"][0]["input_id"], "mapping": MAPPING}]})
    j = wait(c, r.json()["job_id"])
    assert j["status"] == "done", j
    ws_ = c.app_ref.state.ws
    web_results = ws_.results
    prof, desk_results, desk_info, desk_out = _desktop_run(tmp_path)

    assert len(web_results) == len(desk_results) > 250
    for a, b in zip(web_results, desk_results):
        assert (a.report_id, a.classification, a.score, a.meta.get("MRN")) == \
               (b.report_id, b.classification, b.score, b.meta.get("MRN"))
        assert a.measures == b.measures
        assert a.meta.get("Duplicate") == b.meta.get("Duplicate")
    web_xlsx = ws_.artifact(j["result"]["artifact"]["id"])["path"]
    wv, dv = _sheet_values(web_xlsx), _sheet_values(desk_out)
    wi, di = dict(wv.pop("Run info")[1:]), dict(dv.pop("Run info")[1:])
    diff = {k for k in wi.keys() | di.keys() if wi.get(k) != di.get(k)}
    assert Path(wi["Input"]).name == Path(di["Input"]).name             # same file; the web copy lives in uploads
    diff.discard("Input")
    assert diff <= RUN_INFO_VARIES, diff                                  # only time / where the output was written
    assert wv == dv                                                         # every results sheet, cell for cell

    # ---------------------------------------------------------------- review sample (same seed both sides)
    plan = c.post("/api/research/review-plan", json={"review_deid": True}).json()
    seed = plan["seed"]
    desk_plan = services.plan_review_sample(desk_results, ws_.policy(), True, seed=seed)
    assert plan["units"] == len(desk_plan.sample) and plan["unit"] == desk_plan.unit
    assert [x["key"] for x in plan["items"]] == [x["key"] for x in desk_plan.privacy_items]
    decisions = {x["key"]: {"action": "redact"} for x in plan["items"]}
    bad = c.post("/api/research/review-sample", json={"plan_id": plan["plan_id"], "reviewers": "R1, R2",
                                                     "decisions": decisions, "acknowledged_by": ""})
    if plan["items"]:
        assert bad.status_code == 400                                       # privacy review must be attributed
    s = c.post("/api/research/review-sample", json={"plan_id": plan["plan_id"], "reviewers": "R1, R2",
                                                   "decisions": decisions, "acknowledged_by": "Tester"})
    assert s.status_code == 200, s.text
    s = s.json()
    wbs = [a for a in s["artifacts"] if a["kind"] == "reviewer workbook"]
    key = next(a for a in s["artifacts"] if a["kind"] == "key file")
    assert len(wbs) == 2 and s["units"] == plan["units"]

    # ---------------------------------------------------------------- reviewer 1 and 2
    f1 = _fill(_download(c, wbs[0]), tmp_path / "r1.xlsx", r1_answer)
    f2 = _fill(_download(c, wbs[1]), tmp_path / "r2.xlsx", r2_answer)
    kbytes = _download(c, key)
    kname = "key" + Path(key["name"]).suffix
    up1 = upload(c, [("r1.xlsx", f1.read_bytes())]).json()
    upk = upload(c, [(kname, kbytes)]).json()
    ins = c.post("/api/research/labels/inspect", json={"upload_id": up1["upload_id"],
                                                       "input_id": up1["inputs"][0]["input_id"]}).json()
    assert ins["coded"] and ins["counts"]["labels"] > 0 and ins["design_id"]
    body = {"upload_id": up1["upload_id"], "input_id": up1["inputs"][0]["input_id"], "id_col": ins["guess"]["id_col"],
            "label_col": ins["guess"]["label_col"], "key": "Review ID", "design": ins["suggested_design"],
            "key_upload_id": upk["upload_id"], "key_input_id": upk["inputs"][0]["input_id"], "which": "first"}
    l1 = c.post("/api/research/labels/load", json=body)
    assert l1.status_code == 200, l1.text
    v1 = l1.json()["validation"]
    assert v1["loaded"] and not v1["two_reviewers"] and v1["reference_choice"].startswith("Reviewer 1")
    up2 = upload(c, [("r2.xlsx", f2.read_bytes())]).json()
    l2 = c.post("/api/research/labels/load", json={**body, "upload_id": up2["upload_id"],
                                                    "input_id": up2["inputs"][0]["input_id"], "which": "second"})
    assert l2.status_code == 200, l2.text
    v2 = l2.json()["validation"]
    assert v2["two_reviewers"] and v2["inter_rater"]["units"] == plan["units"]
    assert v2["inter_rater"]["disagreements"] > 0

    # desktop side: the same transitions on the desktop results, from the same files
    def states_of(path):
        lf = services.read_label_file(path)
        st = services.collect_labels(lf.header, lf.rows, lf.guess["id_col"], lf.guess["label_col"], lf.coded)
        info = services.labels_workbook_info(lf.path, lf.header, lf.rows, lf.guess["id_col"], lf.meta)
        return lf, st, info
    kp = tmp_path / kname
    kp.write_bytes(kbytes)
    lf1, st1, info1 = states_of(f1)
    dst, _w = services.first_reviewer(desk_results, ws_.policy(), prof, st1["labels"], "Review ID",
                                      len(st1["unrecognised"]), ins["suggested_design"], lf1.meta.get("Design ID", ""),
                                      info1, st1, key_path=str(kp))
    lf2, st2, info2 = states_of(f2)
    dst = services.second_reviewer(dst, desk_results, ws_.policy(), st2["labels"], "Review ID",
                                   lf2.meta.get("Design ID", ""), info2, st2)
    wst = ws_.vstate
    for k in ("strict", "lenient", "strict_w", "lenient_w", "matched", "label counts"):
        assert json.dumps(wst.val.get(k), default=str, sort_keys=True) == \
               json.dumps(dst.val.get(k), default=str, sort_keys=True), k
    for k in ("3-category kappa", "binary kappa", "units", "disagreements"):
        assert json.dumps(wst.val["inter_rater"].get(k), default=str) == \
               json.dumps(dst.val["inter_rater"].get(k), default=str), k

    # ---------------------------------------------------------------- adjudication and reference
    ex = c.post("/api/research/adjudication/export")
    assert ex.status_code == 200, ex.text
    adj = _fill_adjudication(_download(c, ex.json()["artifact"]), tmp_path / "adj.xlsx")
    upa = upload(c, [("adj.xlsx", adj.read_bytes())]).json()
    im = c.post("/api/research/adjudication/import", json={"upload_id": upa["upload_id"],
                                                           "input_id": upa["inputs"][0]["input_id"]})
    assert im.status_code == 200, im.text
    assert im.json()["decided"] == ex.json()["units"]
    from accio.reference import REF_ADJ
    ref = c.post("/api/research/reference", json={"choice": REF_ADJ})
    assert ref.status_code == 200, ref.text
    vr = ref.json()
    assert vr["reference_choice"].startswith("Adjudicated") and vr["adjudication_id"]
    dst, n = services.add_adjudication(dst, adj, desk_results, ws_.policy(), prof)
    dst = services.choose_reference(dst, REF_ADJ, desk_results, ws_.policy(), prof)
    assert ws_.vstate.adjudication_id == dst.adjudication_id
    assert json.dumps(ws_.vstate.ref_labels, sort_keys=True, default=str) == \
           json.dumps(dst.ref_labels, sort_keys=True, default=str)

    # M1: loading a new reviewer 1 clears the adjudication AND its ID (no stale ID on later results)
    l1b = c.post("/api/research/labels/load", json=body).json()["validation"]
    assert not l1b["adjudication_id"] and not l1b["two_reviewers"]

    # ---------------------------------------------------------------- report and learning
    rep = c.post("/api/research/validation-report")
    assert rep.status_code == 200 and _download(c, rep.json())[:2] == b"PK"
    lr = c.post("/api/research/learn")
    assert lr.status_code == 200, lr.text
    # desktop: the same learning call on the desktop state (reference chosen again after reloading reviewer 1 above)
    dst1, _w = services.first_reviewer(desk_results, ws_.policy(), prof, st1["labels"], "Review ID",
                                       len(st1["unrecognised"]), ins["suggested_design"],
                                       lf1.meta.get("Design ID", ""), info1, st1, key_path=str(kp))
    dl = tmp_path / "desk_profiles"
    dl.mkdir()
    _p, d, summary = services.learn_profile(desk_results, dst1.val, dst1.labels_in_use, prof, ws_.policy(), dl,
                                            dst1.rater1, dst1.rater2_states, dst1.reference_choice)
    def norm(x):
        if isinstance(x, dict):
            return {k: norm(v) for k, v in x.items()}
        if isinstance(x, (list, tuple)):
            return [norm(v) for v in x]
        return None if isinstance(x, float) and x != x else x
    assert norm(json.loads(json.dumps(summary, default=str))) == norm(lr.json()["summary"])

    # corrections are never part of validation or learning: a correction changes no metric
    before = json.dumps(ws_.vstate.val.get("strict"), default=str)
    key0 = c.get("/api/cohort", params={"limit": 1}).json()["rows"][0]["key"]
    rk = c.get(f"/api/patients/{key0}").json()["reports"][0]
    assert c.post("/api/corrections", json={"report_key": rk["report_key"], "field": "Classification",
                                            "value": "Unlikely" if rk["classification"] != "Unlikely" else "Likely",
                                            "reviewer": "Dr Test"}).status_code == 200
    assert json.dumps(ws_.vstate.val.get("strict"), default=str) == before
    assert all(r.classification == d.classification for r, d in zip(ws_.results, desk_results))


def test_unsupported_file_in_folder_is_listed_not_rejected(web, tmp_path):     # noqa: F811
    r = upload(web, [("caseA/r1.txt", b"Saccular aneurysm of the left MCA, 5 mm."), ("caseA/old.doc", b"\xd0\xcf")])
    assert r.status_code == 200, r.text
    assert r.json()["skipped"] == ["caseA/old.doc"]
    stored = web.app_ref.state.uploads.get(r.json()["upload_id"]).root / "caseA" / "old.doc"
    assert stored.exists() and stored.stat().st_size == 0                     # content never kept
    assert upload(web, [("old.doc", b"\xd0\xcf")]).status_code == 400         # a loose unsupported file is refused
