"""The Accio Web API and static frontend (FastAPI). Create with create_app(); see launcher.py for running it."""
from __future__ import annotations

import logging
import os
import platform
import secrets
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from .. import __version__, services
from ..appdirs import profiles_dir
from ..corrections import corrected_rows
from ..engine import analyze
from .jobs import Jobs, safe_trace
from .security import CSRF_HEADER, SESSION_COOKIE, Guard, Sessions
from .storage import (State, load_web_settings, outputs_dir, projects_dir, save_web_settings, uploads_dir,
                      web_root)
from .uploads import TABLE_EXT, UploadError, Uploads
from .workspace import NotFound, WebError, Workspace, jsonable, list_profiles, load_profile, profile_view

log = logging.getLogger("accio.web")
STATIC = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent.parent)) / "accio" / "web" / "static"
if not STATIC.exists():
    STATIC = Path(__file__).resolve().parent / "static"


# --------------------------------------------------------------------------- request bodies
class SessionBody(BaseModel):
    token: str = Field(max_length=200)


class NameBody(BaseModel):
    name: str = Field(max_length=200)


class InputBody(BaseModel):
    upload_id: str = Field(max_length=64)
    input_id: str = Field(max_length=400)
    mapping: dict = Field(default_factory=dict)
    sheet: Optional[str] = Field(default=None, max_length=200)
    patient_folders: bool = False
    label: str = Field(default="", max_length=200)


class AnalysisBody(BaseModel):
    inputs: list[InputBody] = Field(min_length=1, max_length=50)
    profile: str = Field(max_length=300)
    options: dict = Field(default_factory=dict)


class CorrectionBody(BaseModel):
    report_key: str = Field(max_length=64)
    field: str = Field(max_length=40)
    measurement: str = Field(default="", max_length=200)
    value: Any = None
    reviewer: str = Field(max_length=120)
    reason: str = Field(default="", max_length=2000)


class WithdrawBody(BaseModel):
    reviewer: str = Field(max_length=120)
    reason: str = Field(default="", max_length=2000)


class PlanBody(BaseModel):
    review_deid: bool = True


class SampleBody(BaseModel):
    plan_id: str = Field(max_length=64)
    reviewers: str = Field(default="Reviewer 1", max_length=1000)
    decisions: dict = Field(default_factory=dict)
    acknowledged_by: str = Field(default="", max_length=120)
    overwrite: bool = False


class LabelFileBody(BaseModel):
    upload_id: str = Field(max_length=64)
    input_id: str = Field(max_length=400)
    sheet: Optional[str] = Field(default=None, max_length=200)


class LabelsBody(LabelFileBody):
    id_col: str = Field(max_length=300)
    label_col: str = Field(max_length=300)
    key: str = Field(max_length=40)
    design: str = Field(default="", max_length=200)
    key_upload_id: Optional[str] = Field(default=None, max_length=64)
    key_input_id: Optional[str] = Field(default=None, max_length=400)
    confirm_vocabulary: bool = False
    which: str = Field(default="first", pattern="^(first|second)$")


class ReferenceBody(BaseModel):
    choice: str = Field(max_length=300)


class FileRefBody(BaseModel):
    upload_id: str = Field(max_length=64)
    input_id: str = Field(max_length=400)


class TestBody(BaseModel):
    profile: str = Field(max_length=300)
    text: str = Field(max_length=200_000)


class BackupBody(BaseModel):
    name: str = Field(max_length=300)


def create_app(port_ref=lambda: 8765, data_check=True) -> FastAPI:
    app = FastAPI(title="Accio Web", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    sessions = Sessions()
    state = State()
    interrupted = state.mark_interrupted()
    uploads = Uploads()
    uploads.cleanup(max_age_hours=0)          # uploads live only while the server runs (they hold patient data)
    ws = Workspace(state, uploads)
    jobs = Jobs(state)
    app.state.sessions, app.state.ws, app.state.jobs, app.state.uploads = sessions, ws, jobs, uploads
    app.state.instance = secrets.token_hex(16)
    app.state.interrupted_at_start = interrupted
    app.add_middleware(Guard, sessions=sessions, port_ref=port_ref)

    def err(status, code, msg):
        return JSONResponse({"code": code, "message": msg}, status_code=status)

    @app.exception_handler(services.ServiceError)
    async def _svc(_req, e: services.ServiceError):
        status = {"input": 400, "integrity": 409, "refused": 409, "locked": 423, "failed": 500,
                  "incomplete": 500, "cancelled": 409}.get(e.code, 400)
        return JSONResponse({"code": e.code, "message": str(e), "warning": getattr(e, "warning", "") or ""},
                            status_code=status)

    @app.exception_handler(WebError)
    async def _web(_req, e: WebError):
        return err(e.status, e.code, str(e))

    @app.exception_handler(UploadError)
    async def _up(_req, e: UploadError):
        return err(400, "upload", str(e))

    @app.exception_handler(Exception)
    async def _any(_req, e: Exception):
        ref = secrets.token_hex(4)
        log.error("request failed (%s): %s", ref, safe_trace(e))
        return err(500, "internal", f"Unexpected error (reference {ref}). Nothing about the request was logged "
                                    "except where in the program it happened.")

    # ------------------------------------------------------------------ session
    @app.get("/api/health")
    def health():
        return {"app": "accio-web", "instance": app.state.instance, "version": __version__}

    @app.post("/api/session")
    def session(body: SessionBody):
        got = sessions.exchange(body.token)
        if got is None:
            return err(401, "session", "This sign-in link was already used or has expired. Use “Open in browser” "
                                       "in the Accio Web window.")
        sid, csrf = got
        r = JSONResponse({"csrf": csrf})
        r.set_cookie(SESSION_COOKIE, sid, httponly=True, samesite="strict", secure=False, path="/")
        return r

    @app.get("/api/session/state")
    def session_state(request: Request):
        return {"csrf": request.state.session["csrf"], "project": ws.summary(), "version": __version__,
                "interrupted_jobs": app.state.interrupted_at_start}

    @app.post("/api/session/end")
    def session_end(request: Request):
        sessions.end(request.cookies.get(SESSION_COOKIE))
        r = JSONResponse({"ok": True})
        r.delete_cookie(SESSION_COOKIE, path="/")
        return r

    # ------------------------------------------------------------------ projects
    @app.get("/api/projects")
    def projects():
        return {"projects": ws.projects(), "current": ws.summary()}

    @app.post("/api/projects")
    def project_create(body: NameBody):
        return ws.create(body.name)

    @app.post("/api/projects/{pid}/open")
    def project_open(pid: str):
        return ws.open(pid)

    @app.post("/api/projects/{pid}/delete")
    def project_delete(pid: str):
        ws.delete_project(pid)
        return {"ok": True}

    @app.post("/api/projects/import")
    def project_import(body: FileRefBody):
        u = uploads.get(body.upload_id)
        p = u.path_of(body.input_id)
        if p.suffix.lower() != ".accio":
            raise WebError("Choose an .accio project file.")
        return ws.import_project(p)

    @app.get("/api/project")
    def project():
        return ws.summary()

    @app.post("/api/project/save")
    def project_save():
        ws.save()
        return ws.summary()

    @app.post("/api/project/rename")
    def project_rename(body: NameBody):
        return ws.rename(body.name)

    @app.post("/api/project/close")
    def project_close():
        if ws.project_id:
            ws.save()
        ws.close()
        return {"ok": True}

    @app.get("/api/project/backups")
    def backups():
        return {"backups": ws.backups()}

    @app.post("/api/project/backups/restore")
    def backup_restore(body: BackupBody):
        return ws.restore_backup(body.name)

    @app.post("/api/project/export")
    def project_export():
        return ws.export_project()

    # ------------------------------------------------------------------ uploads and inputs
    @app.post("/api/uploads")
    async def upload(files: list[UploadFile] = File(...), paths: list[str] = Form(default=[])):
        if not files:
            raise UploadError("No files were sent.")
        u = uploads.create()
        total = 0
        try:
            for i, f in enumerate(files):
                total += await uploads.add_file(u, f, paths[i] if i < len(paths) and paths[i] else f.filename)
        except UploadError:
            shutil.rmtree(u.root, ignore_errors=True)
            uploads.items.pop(u.id, None)
            raise
        return {"upload_id": u.id, "bytes": total, "inputs": u.inputs(), "skipped": u.skipped}

    @app.get("/api/uploads/{uid}/preview")
    def preview(uid: str, input_id: str, sheet: Optional[str] = None, header_row: Optional[int] = None):
        from ..ingest import detect_header_row, guess_mapping, mapping_warnings, preview_rows, sheet_names, \
            split_header
        p = uploads.get(uid).path_of(input_id)
        if p.suffix.lower() not in TABLE_EXT:
            raise WebError("Only spreadsheets have columns to map.")
        try:
            sheets = sheet_names(p) if p.suffix.lower() in (".xlsx", ".xlsm") else []
            rows = preview_rows(p, sheet or None, 60)
        except Exception as e:            # noqa: BLE001
            raise WebError(f"The spreadsheet could not be read ({type(e).__name__}).") from e
        hr = header_row if header_row is not None else detect_header_row(rows)
        header, data = split_header(rows, hr)
        guess = guess_mapping(header, data)
        return {"sheets": sheets, "sheet": sheet or (sheets[0] if sheets else ""), "header_row": hr,
                "header": header, "rows": data[:8], "guess": guess,
                "warnings": mapping_warnings(guess, header, data)}

    # ------------------------------------------------------------------ analysis
    @app.post("/api/analysis")
    def analysis(body: AnalysisBody):
        ws.require_project()
        prof = load_profile(body.profile)
        st = load_web_settings()
        o = {**{k: st[k] for k in ("dups", "policy", "followup", "stable_pct", "deid", "pseudo", "include_text")},
             **{k: v for k, v in body.options.items() if k in ("dups", "policy", "followup", "stable_pct", "deid",
                                                                 "pseudo", "include_text")}}
        if o["dups"] not in ("Mark", "Remove", "Keep"):
            raise WebError("Duplicate handling must be Mark, Remove or Keep.")
        from ..eligibility import POLICIES
        if o["policy"] not in POLICIES:
            raise WebError("Unknown duplicate policy.")
        try:
            o["stable_pct"] = float(o["stable_pct"])
        except (TypeError, ValueError):
            raise WebError("The stable margin must be a number.") from None
        specs = []
        for i in body.inputs:
            u = uploads.get(i.upload_id)
            p = u.path_of(i.input_id)
            is_table = i.input_id.startswith("t:")
            if i.input_id.startswith("p:"):
                raise WebError("A project file is not an input; open it under Projects.")
            m = dict(i.mapping)
            if is_table and (not m.get("MRN") or not m.get("Report text")):
                raise WebError("Choose the MRN column and the Report text column for every spreadsheet.")
            specs.append(services.InputSpec(str(p), is_table, m, i.sheet or None, i.patient_folders,
                                            i.label or (p.name if is_table else (p.name if p.name != "_documents"
                                                                                 else "Documents"))))
        out = ws.out_dir() / f"results-{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(3)}.xlsx"
        pid = ws.project_id

        def run(progress, stage, cancelled):
            tmp = out.with_name(out.stem + ".part.xlsx")
            if len(specs) == 1:
                s = specs[0]
                r = services.run_analysis(prof, s.path, s.is_table, s.mapping, s.sheet, str(tmp),
                                          bool(o["include_text"]), o, patient_folders=s.patient_folders,
                                          progress=progress, stage=stage, cancel=cancelled)
                sources = [{"label": s.label, "file": Path(s.path).name, "type": "spreadsheet" if s.is_table
                            else "folder of files", "sha256": r.run_info.get("Input SHA-256", ""),
                            "reports": len(r.results), "unreadable": len(r.problems),
                            "mapping": {k: v for k, v in s.mapping.items() if k in services.MAPPING_ROLES}}]
            else:
                r = services.run_analysis_inputs(prof, specs, str(tmp), bool(o["include_text"]), o,
                                                 progress=progress, stage=stage, cancel=cancelled)
                sources = r.sources
            os.replace(tmp, out)
            if ws.project_id != pid:
                raise services.RefusedError("The project was closed while the analysis ran; results not kept.")
            art = ws.set_results(r, prof, o, sources, out)
            return {"artifact": art, "reports": len(r.results), "problems": len(r.problems),
                    "summary": r.summary}
        jid = jobs.start("analysis", pid, run)
        return {"job_id": jid}

    @app.get("/api/jobs")
    def jobs_list():
        return {"jobs": jobs.recent()}

    @app.get("/api/jobs/{jid}")
    def job(jid: str):
        j = jobs.get(jid)
        if j is None:
            raise NotFound("Unknown job.")
        return jsonable(j)

    @app.post("/api/jobs/{jid}/cancel")
    def job_cancel(jid: str):
        return {"cancelling": jobs.cancel(jid)}

    # ------------------------------------------------------------------ cohort
    @app.get("/api/cohort")
    def cohort(q: str = "", cls: str = "", warnings: bool = False, sort: str = "classification",
               desc: bool = True, offset: int = 0, limit: int = 100):
        ws.require_results()
        limit = max(1, min(limit, 500))
        return ws.cohort().table(ws.sections["corrections"], q[:200], cls, warnings, sort, desc, max(0, offset),
                                 limit)

    @app.get("/api/patients/{key}")
    def patient(key: str):
        ws.require_results()
        p = ws.cohort().patient(key, ws.sections["corrections"])
        if p is None:
            raise NotFound("Unknown patient.")
        return jsonable(p)

    @app.get("/api/patients/{key}/timeline")
    def timeline(key: str):
        ws.require_results()
        t = ws.cohort().timeline(key)
        if t is None:
            raise NotFound("No timeline: unknown patient, or reports without an MRN.")
        return jsonable(t)

    # ------------------------------------------------------------------ corrections
    @app.get("/api/corrections")
    def corrections():
        ws.require_project()
        return {"corrections": jsonable(ws.sections["corrections"])}

    @app.post("/api/corrections")
    def correction_add(body: CorrectionBody):
        return jsonable(ws.add_correction(body.model_dump()))

    @app.post("/api/corrections/{cid}/withdraw")
    def correction_withdraw(cid: str, body: WithdrawBody):
        return jsonable(ws.withdraw_correction(cid, body.model_dump()))

    @app.get("/api/corrected")
    def corrected(only: bool = True, offset: int = 0, limit: int = 200):
        ws.require_results()
        rows = corrected_rows(ws.results, ws.sections["corrections"])
        if only:
            rows = [r for r in rows if r["corrected"]]
        return {"total": len(rows), "rows": jsonable(rows[max(0, offset):max(0, offset) + max(1, min(limit, 500))])}

    @app.post("/api/corrected/export")
    def corrected_export():
        return ws.export_corrected()

    # ------------------------------------------------------------------ research
    @app.post("/api/research/review-plan")
    def review_plan(body: PlanBody):
        pid, plan = ws.review_plan(body.review_deid)
        return jsonable({"plan_id": pid, "units": len(plan.sample), "unit": plan.unit, "seed": plan.seed,
                         "deid": plan.deid, "preview": plan.preview, "items": plan.privacy_items,
                         "per_class": dict(services.REVIEW_PER_CLASS)})

    @app.post("/api/research/review-sample")
    def review_sample(body: SampleBody):
        return jsonable(ws.create_review_sample(body.plan_id, body.reviewers, body.decisions, body.acknowledged_by,
                                                body.overwrite))

    def _label_file(b: LabelFileBody):
        p = uploads.get(b.upload_id).path_of(b.input_id)
        if p.suffix.lower() not in TABLE_EXT:
            raise WebError("Choose the reviewer workbook (.xlsx) or a label file (.csv).")
        return services.read_label_file(p, b.sheet)

    @app.post("/api/research/labels/inspect")
    def labels_inspect(body: LabelFileBody):
        lf = _label_file(body)
        from ..research import DESIGNS
        out = {"sheets": lf.sheets, "sheet": lf.sheet, "header": lf.header, "guess": lf.guess, "coded": lf.coded,
               "design_id": lf.meta.get("Design ID", ""), "designs": list(DESIGNS),
               "suggested_design": DESIGNS[0] if lf.meta.get("Design ID") else "Unknown"}
        try:
            st = services.collect_labels(lf.header, lf.rows, lf.guess["id_col"], lf.guess["label_col"], lf.coded)
            out["counts"] = {"labels": len(st["labels"]), "positive": sum(st["labels"].values()),
                             "indeterminate": len(st["indeterminate"]), "conflicting": len(st["conflicting"]),
                             "unrecognised": len(st["unrecognised"])}
            out["vocabulary"] = [{"word": w, "read_as": m, "n": n}
                                 for (w, m), n in services.label_vocabulary_for(lf, lf.guess["label_col"]).items()]
        except services.InputError as e:
            out["problem"] = str(e)
        return jsonable(out)

    @app.post("/api/research/labels/load")
    def labels_load(body: LabelsBody):
        ws.require_results()
        lf = _label_file(body)
        st = services.collect_labels(lf.header, lf.rows, body.id_col, body.label_col, lf.coded)
        if not st["labels"] and not st["indeterminate"]:
            raise WebError("No usable labels found — check the columns.")
        if not lf.coded and services.label_vocabulary_for(lf, body.label_col) and not body.confirm_vocabulary:
            raise WebError("This file uses words instead of 1 / 0 / I. Confirm how each word is read first.")
        from ..research import DESIGNS
        design = body.design if body.design in DESIGNS else "Unknown"
        info = services.labels_workbook_info(lf.path, lf.header, lf.rows, body.id_col, lf.meta)
        key_path = None
        if body.key_upload_id and body.key_input_id:
            key_path = str(uploads.get(body.key_upload_id).path_of(body.key_input_id))
        unknown = len(st["unrecognised"])
        with ws.lock:
            if body.which == "first":
                new, warning = services.first_reviewer(ws.results, ws.policy(), ws.profile, st["labels"], body.key,
                                                       unknown, design, lf.meta.get("Design ID", ""), info, st,
                                                       key_path=key_path)
                ws.vstate = new
                ws.audit("reviewer 1 labels loaded", f"{len(st['labels'])} labels")
            else:
                warning = ""
                ws.vstate = services.second_reviewer(ws.vstate, ws.results, ws.policy(), st["labels"], body.key,
                                                     lf.meta.get("Design ID", ""), info, st)
                ws.audit("reviewer 2 labels loaded and compared")
            ws.save()
        return {"warning": warning, "validation": ws.validation_view()}

    @app.get("/api/research/state")
    def research_state():
        ws.require_project()
        return ws.validation_view()

    @app.post("/api/research/reference")
    def reference(body: ReferenceBody):
        ws.require_results()
        with ws.lock:
            ws.vstate = services.choose_reference(ws.vstate, body.choice, ws.results, ws.policy(), ws.profile)
            ws.audit("reference standard chosen", body.choice)
            ws.save()
        return ws.validation_view()

    @app.post("/api/research/adjudication/export")
    def adj_export():
        ws.require_results()
        path = ws.out_dir() / f"adjudication-{datetime.now():%Y%m%d-%H%M%S}.xlsx"
        _out, n, flags = services.export_adjudication_workbook(ws.vstate.val, ws.vstate.rater1, path)
        ws.audit("adjudication workbook exported", f"{n} units")
        art = ws.register(path, "adjudication workbook", f"{ws.name} - adjudication.xlsx")
        return {"artifact": art, "units": n, "privacy_flags": flags}

    @app.post("/api/research/adjudication/import")
    def adj_import(body: FileRefBody):
        ws.require_results()
        p = uploads.get(body.upload_id).path_of(body.input_id)
        with ws.lock:
            ws.vstate, n = services.add_adjudication(ws.vstate, p, ws.results, ws.policy(), ws.profile)
            ws.audit("adjudication imported", f"{n} decided")
            ws.save()
        return {"decided": n, "validation": ws.validation_view()}

    @app.post("/api/research/learn")
    def learn():
        ws.require_results()
        st = ws.vstate
        path, d, summary = services.learn_profile(ws.results, st.val, st.labels_in_use, ws.profile, ws.policy(),
                                                  profiles_dir(), st.rater1, st.rater2_states, st.reference_choice)
        ws.audit("profile learned", d["name"])
        ws.save()
        return jsonable({"profile": path.name, "name": d["name"], "summary": summary})

    @app.post("/api/research/validation-report")
    def validation_report():
        ws.require_results()
        st = ws.vstate
        path = ws.out_dir() / f"validation-{datetime.now():%Y%m%d-%H%M%S}.xlsx"
        services.save_validation_report(st.val, ws.profile, path, st.rater2_states, st.reference_choice)
        ws.audit("validation report saved")
        return ws.register(path, "validation report", f"{ws.name} - validation report.xlsx")

    # ------------------------------------------------------------------ files
    @app.get("/api/artifacts")
    def artifacts():
        return {"artifacts": ws.artifacts_list()}

    @app.get("/api/artifacts/{aid}")
    def artifact(aid: str):
        a = ws.artifact(aid)
        return FileResponse(a["path"], filename=a["name"], media_type="application/octet-stream",
                            content_disposition_type="attachment")

    # ------------------------------------------------------------------ profiles
    @app.get("/api/profiles")
    def profiles():
        return {"profiles": list_profiles()}

    @app.get("/api/profiles/{name}")
    def profile(name: str):
        return jsonable(profile_view(load_profile(name)))

    @app.post("/api/profile-test")
    def profile_test(body: TestBody):
        p = load_profile(body.profile)
        r = analyze(body.text, p)
        return jsonable({"classification": r.classification, "score": r.score, "requirement_met": r.requirement_met,
                         "likely_threshold": p.likely_threshold, "possible_threshold": p.possible_threshold,
                         "found": r.found, "measures": r.measures,
                         "hits": [{"concept": h.concept, "term": h.term, "start": h.start, "end": h.end,
                                   "status": h.status, "contribution": h.contribution, "section": h.section,
                                   "sentence": h.sentence} for h in r.hits]})

    # ------------------------------------------------------------------ settings and diagnostics
    @app.get("/api/settings")
    def settings():
        return load_web_settings()

    @app.put("/api/settings")
    def settings_put(body: dict):
        try:
            return save_web_settings(body)
        except ValueError as e:
            raise WebError(str(e)) from e

    @app.get("/api/diagnostics")
    def diagnostics():
        from ..transact import list_incomplete

        def short(p):
            p = str(p)
            home = str(Path.home())
            return p.replace(home, "~", 1) if p.startswith(home) else p

        def size(d):
            return sum(f.stat().st_size for f in Path(d).rglob("*") if f.is_file()) if Path(d).exists() else 0
        try:
            incomplete = len(list_incomplete())
        except Exception:                 # noqa: BLE001
            incomplete = None
        counts = {s: n for s, n in [(r["status"], r["n"]) for r in state.q(
            "SELECT status, COUNT(*) AS n FROM jobs GROUP BY status")]}
        return {"version": __version__, "python": platform.python_version(), "platform": platform.platform(terse=True),
                "frozen": bool(getattr(sys, "frozen", False)), "frontend_built": (STATIC / "index.html").exists(),
                "storage": {"web data": short(web_root()), "projects": short(projects_dir()),
                            "outputs": short(outputs_dir()), "uploads (temporary)": short(uploads_dir()),
                            "profiles": short(profiles_dir())},
                "sizes_bytes": {"projects": size(projects_dir()), "outputs": size(outputs_dir()),
                                "uploads": size(uploads_dir())},
                "projects": len(ws.projects()), "jobs": counts, "incomplete_transactions": incomplete,
                "interrupted_jobs_at_start": app.state.interrupted_at_start,
                "network": "listening on 127.0.0.1 only; no outbound connections are made by Accio"}

    @app.get("/api/diagnostics/incomplete")
    def incomplete():
        from ..transact import list_incomplete
        return {"incomplete": [{"txid": t.get("txid"), "kind": t.get("kind"), "started": t.get("started"),
                                "state": t.get("state"), "action": t.get("user action required", "")}
                               for t in list_incomplete()]}

    @app.post("/api/diagnostics/recover/{txid}")
    def recover(txid: str):
        """Undo an interrupted export (action "restore": only files byte-identical to what it published are
        removed, earlier versions are put back)."""
        from ..transact import list_incomplete
        from ..transact import recover as tx_recover
        if txid not in {t.get("txid") for t in list_incomplete()}:
            raise NotFound("Unknown interrupted export.")
        try:
            res = tx_recover(txid, "restore")
        except Exception as e:            # noqa: BLE001
            raise services.OperationFailedError(f"Recovery failed ({type(e).__name__}).") from e
        return {"ok": bool(res.get("ok")), "problems": jsonable(res.get("problems", []))}

    # ------------------------------------------------------------------ frontend
    @app.get("/{path:path}")
    def frontend(path: str):
        if path.startswith("api/"):
            return err(404, "not_found", "Unknown API path.")
        f = (STATIC / path).resolve() if path else None
        if f and STATIC.resolve() in f.parents and f.is_file():
            return FileResponse(f)
        idx = STATIC / "index.html"
        if idx.exists():
            return FileResponse(idx, headers={"Cache-Control": "no-store"})
        return Response("Accio Web frontend is not built.", media_type="text/plain", status_code=503)

    app.state.csrf_header = CSRF_HEADER
    return app
