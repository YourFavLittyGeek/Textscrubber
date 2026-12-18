"""The open project of the web app and every operation on it. Research and analysis steps call accio.services
(the same functions as the desktop window), the patient views accio.cohort, corrections accio.corrections."""
from __future__ import annotations

import math
import os
import secrets
import shutil
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

from .. import __version__, services
from ..appdirs import profiles_dir
from ..cohort import Cohort
from ..corrections import CorrectionError, index_results, make_correction, make_withdrawal
from ..engine import Profile
from ..project import ProjectFormatError, list_backups, load_project, save_project
from .storage import outputs_dir, projects_dir


class WebError(Exception):
    """A request the workspace refuses; str() is safe to show."""
    code = "input"
    status = 400


class NotFound(WebError):
    code = "not_found"
    status = 404


def jsonable(x):
    """Validation results and other engine structures -> plain JSON (sets and tuples to lists, NaN to None)."""
    if isinstance(x, dict):
        return {str(k): jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set, frozenset)):
        v = [jsonable(i) for i in x]
        return sorted(v, key=str) if isinstance(x, (set, frozenset)) else v
    if isinstance(x, float):
        return None if math.isnan(x) or math.isinf(x) else x
    if isinstance(x, (str, int, bool)) or x is None:
        return x
    if isinstance(x, Path):
        return x.name
    return str(x)


def list_profiles():
    out = []
    for f in sorted(profiles_dir().glob("*.json")):
        try:
            p = Profile.load(f)
        except Exception:                  # noqa: BLE001 - a broken profile file is listed as unusable
            out.append({"name": f.stem, "file": f.name, "error": "could not be read"})
            continue
        out.append({"name": p.name, "file": f.name, "description": p.description,
                    "learned": bool(p.provenance)})
    return out


def load_profile(file_name) -> Profile:
    name = Path(str(file_name)).name
    f = profiles_dir() / name
    if not name.endswith(".json") or not f.is_file():
        raise NotFound("Unknown profile.")
    return Profile.load(f)


def profile_view(p: Profile):
    return {"name": p.name, "description": p.description, "likely_threshold": p.likely_threshold,
            "possible_threshold": p.possible_threshold,
            "concepts": [{"name": c.name, "weight": c.weight, "terms": list(c.terms)[:200]} for c in p.concepts],
            "required_groups": p.required_groups,
            "measurements": [{"name": m.name, "unit": m.unit, "min_change": m.min_change,
                              "locations": list(m.locations)} for m in p.measurements],
            "provenance": jsonable(p.provenance or {})}


class Workspace:
    def __init__(self, state, uploads):
        self.state, self.uploads = state, uploads
        self.lock = threading.RLock()
        self.secret = secrets.token_bytes(32)   # per server run: patient keys in URLs mean nothing afterwards
        self.close()

    # ------------------------------------------------------------------ project
    def close(self):
        with self.lock:
            self.project_id = None
            self.name = ""
            self.file = None
            self.results = []
            self.profile = None
            self.run_info = {}
            self.run_summary = []
            self.sections = {"sources": [], "runs": [], "corrections": [], "audit": []}
            self.extra = {}
            self.vstate = services.ValidationState()
            self.artifacts = {}
            self.plans = {}
            self._cohort = None
            self.opened_from_version = None

    def require_project(self):
        if not self.project_id:
            raise WebError("Open or create a project first.")

    def require_results(self):
        self.require_project()
        if not self.results:
            raise WebError("Run an analysis first (Import & Process).")

    def audit(self, action, detail=""):
        self.sections["audit"].append({"time": datetime.now().isoformat(timespec="seconds"), "action": action,
                                       "detail": detail, "accio_version": __version__, "interface": "web"})

    def summary(self):
        if not self.project_id:
            return {"open": False}
        return {"open": True, "id": self.project_id, "name": self.name, "reports": len(self.results),
                "patients": len(self.cohort().by_patient) if self.results else 0,
                "profile": self.profile.name if self.profile else None,
                "sources": self.sections["sources"], "runs": self.sections["runs"][-20:],
                "corrections": sum(1 for c in self.sections["corrections"] if c.get("type") == "correction"),
                "audit": self.sections["audit"][-50:], "run_summary": self.run_summary,
                "policy": self.policy(), "opened_from_format": self.opened_from_version,
                "validation": bool(self.vstate.val), "run_info": jsonable({k: v for k, v in self.run_info.items()
                                                                           if k not in ("Input",)})}

    def create(self, name):
        name = str(name or "").strip()[:120]
        if not name:
            raise WebError("Give the project a name.")
        with self.lock:
            self.close()
            self.project_id = uuid.uuid4().hex
            self.name = name
            self.file = projects_dir() / f"{self.project_id}.accio"
            self.audit("project created")
            now = time.time()
            self.state.x("INSERT INTO projects (id, name, file, created, opened) VALUES (?,?,?,?,?)",
                         (self.project_id, name, self.file.name, now, now))
            self.save()
        return self.summary()

    def _extra(self):
        return {**self.extra, "project_id": self.project_id, "project_name": self.name,
                "run_info": self.run_info, "run_summary": self.run_summary, **self.sections,
                "last_output": "", "input": "", "project_path": ""}

    def save(self):
        self.require_project()
        with self.lock:
            try:
                save_project(self.file, self.results, self.profile, self._extra())
            except ProjectFormatError as e:
                raise WebError(str(e)) from e
            except OSError as e:
                raise services.OperationFailedError(f"The project was NOT saved ({type(e).__name__}).") from e
            self.state.x("UPDATE projects SET name=?, opened=? WHERE id=?", (self.name, time.time(),
                                                                              self.project_id))

    def open(self, project_id):
        rows = self.state.q("SELECT * FROM projects WHERE id=?", (str(project_id),))
        if not rows:
            raise NotFound("Unknown project.")
        return self._open_file(projects_dir() / Path(rows[0]["file"]).name, rows[0]["name"])

    def _open_file(self, f, name=None):
        try:
            data = load_project(f)
        except ProjectFormatError as e:
            raise WebError(str(e)) from e
        except Exception as e:             # noqa: BLE001 - not a readable project
            raise WebError(f"The project could not be opened ({type(e).__name__}).") from e
        with self.lock:
            self.close()
            self.project_id = data.get("project_id")
            self.name = name or data.get("project_name") or Path(f).stem
            self.file = Path(f)
            self.results = data["results"]
            self.profile = Profile.from_dict(data["profile"]) if data.get("profile") else None
            self.run_info = data.get("run_info") or {}
            self.run_summary = data.get("run_summary") or []
            self.sections = {k: list(data.get(k) or []) for k in ("sources", "runs", "corrections", "audit")}
            self.opened_from_version = data.get("format_version_read")
            from ..project import MANAGED, SECTIONS
            self.extra = {k: v for k, v in data.items() if k not in MANAGED and k not in SECTIONS
                          and k not in ("format_version_read", "project_id", "project_name")}
            self.state.x("UPDATE projects SET opened=? WHERE id=?", (time.time(), self.project_id))
        return self.summary()

    def import_project(self, path, name=None):
        """A .accio file (1.9 or 1.10) copied into the web app's projects folder and opened. The original file
        is not changed."""
        try:
            data = load_project(path)
        except ProjectFormatError as e:
            raise WebError(str(e)) from e
        except Exception as e:             # noqa: BLE001
            raise WebError(f"This file is not a readable Accio project ({type(e).__name__}).") from e
        pid = data.get("project_id") or uuid.uuid4().hex
        if self.state.q("SELECT id FROM projects WHERE id=?", (pid,)):
            pid = uuid.uuid4().hex             # the same project imported twice: a separate copy
        dest = projects_dir() / f"{pid}.accio"
        shutil.copy2(path, dest)
        nm = str(name or data.get("project_name") or Path(path).stem)[:120]
        now = time.time()
        self.state.x("INSERT INTO projects (id, name, file, created, opened) VALUES (?,?,?,?,?)",
                     (pid, nm, dest.name, now, now))
        self._open_file(dest, nm)
        with self.lock:
            self.project_id = pid
            self.audit("project imported", f"format {self.opened_from_version}")
            self.save()
        return self.summary()

    def rename(self, name):
        self.require_project()
        name = str(name or "").strip()[:120]
        if not name:
            raise WebError("Give the project a name.")
        with self.lock:
            self.name = name
            self.audit("project renamed")
            self.save()
        return self.summary()

    def projects(self):
        rows = self.state.q("SELECT id, name, created, opened, file FROM projects ORDER BY opened DESC")
        return [{"id": r["id"], "name": r["name"], "created": r["created"], "opened": r["opened"],
                 "exists": (projects_dir() / r["file"]).exists()} for r in rows]

    def delete_project(self, project_id):
        """Removes the project from the list and moves its file to the backups folder (never deleted outright)."""
        rows = self.state.q("SELECT * FROM projects WHERE id=?", (str(project_id),))
        if not rows:
            raise NotFound("Unknown project.")
        if project_id == self.project_id:
            self.close()
        f = projects_dir() / rows[0]["file"]
        if f.exists():
            from ..project import backup_dir
            backup_dir().mkdir(parents=True, exist_ok=True)
            shutil.move(str(f), str(backup_dir() / f"{f.stem} removed-{datetime.now():%Y%m%d-%H%M%S}.accio"))
        self.state.x("DELETE FROM projects WHERE id=?", (project_id,))

    def backups(self):
        self.require_project()
        return [{"name": b.name, "time": b.stat().st_mtime, "size": b.stat().st_size}
                for b in list_backups(self.file.stem)]

    def restore_backup(self, name):
        self.require_project()
        b = next((x for x in list_backups(self.file.stem) if x.name == Path(str(name)).name), None)
        if b is None:
            raise NotFound("Unknown backup.")
        load_project(b)                     # must be readable before it replaces anything
        with self.lock:
            save_tmp = Path(str(self.file) + ".restore")
            shutil.copy2(b, save_tmp)
            from ..project import _backup
            _backup(self.file)
            os.replace(save_tmp, self.file)
            pid, nm = self.project_id, self.name
            self._open_file(self.file, nm)
            self.project_id = pid
            self.audit("backup restored", b.name)
            self.save()
        return self.summary()

    def export_project(self):
        self.require_project()
        self.save()
        return self.register(self.file, "project", f"{self.name}.accio", copy=True)

    # ------------------------------------------------------------------ artifacts
    def out_dir(self):
        d = outputs_dir() / (self.project_id or "none")
        d.mkdir(parents=True, exist_ok=True)
        return d

    def register(self, path, kind, name=None, copy=False):
        aid = secrets.token_hex(10)
        p = Path(path)
        if copy:
            dst = self.out_dir() / f"{aid}{p.suffix}"
            shutil.copy2(p, dst)
            p = dst
        self.artifacts[aid] = {"id": aid, "path": p, "kind": kind, "name": name or p.name,
                               "time": time.time()}
        return {"id": aid, "kind": kind, "name": name or p.name}

    def artifact(self, aid):
        a = self.artifacts.get(str(aid))
        if a is None or not Path(a["path"]).is_file():
            raise NotFound("Unknown file.")
        p = Path(a["path"]).resolve()
        allowed = [outputs_dir().resolve(), projects_dir().resolve()]
        from ..transact import default_keys_dir
        allowed.append(Path(default_keys_dir()).resolve())
        if not any(p == d or d in p.parents for d in allowed):
            raise NotFound("Unknown file.")
        return a

    def artifacts_list(self):
        return [{"id": a["id"], "kind": a["kind"], "name": a["name"], "time": a["time"]}
                for a in sorted(self.artifacts.values(), key=lambda a: -a["time"])]

    # ------------------------------------------------------------------ analysis results
    def policy(self):
        from ..eligibility import DEFAULT_POLICY, POLICIES
        v = (self.run_info or {}).get("Duplicate policy (research analyses)", DEFAULT_POLICY)
        return v if v in POLICIES else DEFAULT_POLICY

    def cohort(self) -> Cohort:
        if self._cohort is None:
            from ..followup import STABLE_PCT_DEFAULT
            pct = self.run_info.get("_stable_pct", STABLE_PCT_DEFAULT)
            self._cohort = Cohort(self.results, self.secret, self.policy(), self.profile, pct)
        return self._cohort

    def set_results(self, run, profile, opts, sources, out_path):
        with self.lock:
            self.results = run.results
            self.profile = profile
            self.run_info = dict(run.run_info)
            self.run_info["_stable_pct"] = opts.get("stable_pct", 10.0)
            if isinstance(self.run_info.get("Input"), str) and len(sources) == 1:
                self.run_info["Input"] = sources[0]["label"]        # a file name, never a full path
            self.run_summary = run.summary
            self.vstate = services.ValidationState()                # new results: earlier labels no longer apply
            self.plans = {}
            self._cohort = None
            rid = uuid.uuid4().hex[:12]
            self.sections["sources"] = sources
            self.sections["runs"].append({"run_id": rid, "time": datetime.now().isoformat(timespec="seconds"),
                                          "reports": len(run.results), "profile": profile.name,
                                          "inputs": [s["label"] for s in sources], "accio_version": __version__,
                                          "options": {k: opts.get(k) for k in ("dups", "policy", "followup",
                                                                               "stable_pct", "deid", "pseudo")}})
            if self.sections["corrections"]:
                self.audit("analysis re-run", "earlier corrections refer to the previous results and are kept as "
                                              "history; they apply only where the same report is present")
            self.audit("analysis run", f"{len(run.results)} reports, profile {profile.name}")
            art = self.register(out_path, "results", f"{self.name} - results.xlsx")
            self.save()
            return art

    # ------------------------------------------------------------------ corrections
    def add_correction(self, body):
        self.require_results()
        idx = index_results(self.results)
        try:
            c = make_correction(idx, body.get("report_key"), body.get("field"), body.get("value"),
                                body.get("reviewer"), project_id=self.project_id, profile=self.profile,
                                measurement=body.get("measurement") or "", reason=body.get("reason") or "")
        except CorrectionError as e:
            raise WebError(str(e)) from e
        with self.lock:
            self.sections["corrections"].append(c)
            self.audit("correction recorded", f"{c['field']} of one report")
            self.save()
        return c

    def withdraw_correction(self, cid, body):
        self.require_project()
        try:
            w = make_withdrawal(self.sections["corrections"], cid, body.get("reviewer"), body.get("reason") or "")
        except CorrectionError as e:
            raise WebError(str(e)) from e
        with self.lock:
            self.sections["corrections"].append(w)
            self.audit("correction withdrawn")
            self.save()
        return w

    def export_corrected(self):
        """A separate workbook: original and corrected values side by side, plus the correction log."""
        from openpyxl import Workbook
        from ..corrections import corrected_rows
        self.require_results()
        rows = corrected_rows(self.results, self.sections["corrections"])
        wb = Workbook()
        ws = wb.active
        ws.title = "Corrected results"
        fields = sorted({f for r in rows for f in r["fields"]})
        ws.append(["Report", "Report ID", "Any correction"] + [x for f in fields for x in
                                                              (f"{f} (Accio's original output)", f"{f} (corrected)")])
        for r in rows:
            ws.append([r["source"], r["report_id"], "yes" if r["corrected"] else ""] +
                      [x for f in fields for x in ((r["fields"].get(f) or {}).get("original", ""),
                                                   (r["fields"].get(f) or {}).get("corrected"))])
        log = wb.create_sheet("Correction log")
        cols = ["id", "type", "time", "reviewer", "report_id", "field", "measurement", "original", "corrected",
                "reason", "withdraws", "profile", "profile_digest", "accio_version", "project_id"]
        log.append(cols)
        for c in self.sections["corrections"]:
            log.append([jsonable(c.get(k, "")) if not isinstance(c.get(k), (int, float)) else c.get(k)
                        for k in cols])
        about = wb.create_sheet("About")
        for line in ("Corrected values are a separate, attributed overlay. Accio's original output is unchanged and "
                     "is shown beside every corrected value.",
                     "Corrected values are NOT used for learning, validation, sampling or the reference standard.",
                     f"Project: {self.name} ({self.project_id}); Accio {__version__}; "
                     f"exported {datetime.now():%Y-%m-%d %H:%M}"):
            about.append([line])
        tmp = self.out_dir() / f".corrected-{secrets.token_hex(4)}.xlsx.tmp"
        wb.save(tmp)
        dst = self.out_dir() / f"corrected-{datetime.now():%Y%m%d-%H%M%S}.xlsx"
        os.replace(tmp, dst)
        self.audit("corrected results exported")
        self.save()
        return self.register(dst, "corrected", f"{self.name} - corrected results.xlsx")

    # ------------------------------------------------------------------ research
    def review_plan(self, review_deid=True):
        self.require_results()
        plan = services.plan_review_sample(self.results, self.policy(), review_deid)
        pid = secrets.token_hex(8)
        self.plans = {pid: plan}            # one pending plan at a time
        return pid, plan

    def create_review_sample(self, plan_id, reviewers, decisions, acknowledged_by, overwrite=False):
        self.require_results()
        plan = self.plans.get(str(plan_id))
        if plan is None:
            raise WebError("The review sample plan expired; start again.")
        keys = {i["key"] for i in plan.privacy_items}
        if plan.privacy_items and not str(acknowledged_by or "").strip():
            raise WebError("Enter your name to record who completed the privacy review.")
        clean = {}
        for k, d in (decisions or {}).items():
            if k in keys:
                a = (d or {}).get("action")
                if a not in ("redact", "edit", "keep"):
                    raise WebError("Each flagged passage needs a decision: redact, edit or keep.")
                clean[k] = {"action": a, "text": str(d.get("text") or ""), "reason": str(d.get("reason") or "")}
        privacy = {"decisions": clean, "acknowledged_by": str(acknowledged_by or "").strip()}
        name = f"{self.name} review sample {datetime.now():%Y-%m-%d %H%M%S}.xlsx"
        path = self.out_dir() / services.safe_filename(name)
        files = services.review_sample_files(path, reviewers or "Reviewer 1")
        out = services.create_review_sample(plan, path, self.results, self.policy(), self.profile, files, privacy,
                                            overwrite=overwrite)
        _p, key_path = out
        arts = [self.register(w, "reviewer workbook", w.name) for w in files.workbooks]
        arts.append(self.register(key_path, "key file", Path(key_path).name))
        self.plans = {}
        self.audit("review sample created", f"{len(plan.sample)} units, {len(files.workbooks)} reviewer workbook(s)")
        self.save()
        return {"artifacts": arts, "units": len(plan.sample), "unit": plan.unit,
                "key_warnings": files.key_warnings, "cleanup_error": getattr(out, "cleanup_error", None)}

    def validation_view(self):
        st = self.vstate
        if not st.val:
            return {"loaded": False}
        v = st.val
        keep = ("matched", "labels", "key", "strict", "lenient", "strict_w", "lenient_w", "strict_w_status",
                "lenient_w_status", "label counts", "reference", "unknown", "weighted_note", "profile provenance",
                "design", "provenance")
        out = {k: v.get(k) for k in keep if k in v}
        out["errors"] = len(v.get("errors") or [])
        ir = v.get("inter_rater")
        if ir:
            out["inter_rater"] = {k: ir.get(k) for k in ("units", "3-category kappa", "binary kappa",
                                                          "3-category n", "binary n (both positive or negative)",
                                                          "Missing labels (reviewer 1)", "Missing labels (reviewer 2)",
                                                          "interval status", "accio") if k in ir}
            out["inter_rater"]["disagreements"] = len(ir.get("disagreements") or [])
        out.update({"loaded": True, "two_reviewers": st.two_reviewers, "reference_choice": st.reference_choice,
                    "adjudication_id": st.adjudication_id,
                    "adjudicated": sum(1 for x in (st.adjudication or {}).values()
                                       if x.get("status") == "adjudicated"),
                    "coded": bool((st.rater1 or {}).get("coded")),
                    "design_id": (st.rater1 or {}).get("design_id", "")})
        from ..reference import CHOICES
        out["choices"] = list(CHOICES)
        return jsonable(out)
