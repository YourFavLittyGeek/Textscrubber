"""Shared application services (1.10).

The research-relevant orchestration that used to live inside the desktop window (gui.py) - running an analysis,
creating a reviewer sample, loading and verifying reviewer labels, adjudication, the reference standard, learning
and the validation report - is here, as plain functions that any interface can call. The desktop GUI keeps the
dialogs, file pickers, confirmations, progress display and messages; it passes the user's answers in and shows the
errors raised here. The local web interface (accio.web) calls the same functions.

Nothing here implements a classification, statistic, sampling or verification rule: every rule stays in its own
module (engine, pipeline, research, reference, export, transact ...). The checks below are the same checks, in the
same order, with the same refusal texts, that the GUI performed before 1.10.

This module must not import a GUI toolkit (tests check that).

Errors. Every refusal raises a ServiceError subclass whose str() is a message safe to show to the user (it names
files and counts, never report text):
  InputError          the input is missing, unusable or in the wrong state ("load the first reviewer first")
  IntegrityError      a verification failed: the files do not belong together or were changed
  RefusedError        a guard deliberately refused the operation (e.g. validating on training patients)
  FileLockedError     a destination file is open in another program; nothing was written
  OperationFailedError  the operation failed (disk, permissions) and was undone; nothing was written
  IncompleteError     an operation failed and could not be fully undone; the message says what to do
  CancelledError      the user cancelled a long operation at a safe point; nothing was written
Each class has a short `code` ("input", "integrity", ...) for programmatic callers. Messages name files by their
file name only (never a full path) and never quote report text or patient identifiers.

State. The validation state (the "val" result, reviewer 1, reviewer 2, adjudication, reference choice) is held by
the caller in a ValidationState; the transition functions (first_reviewer, second_reviewer, choose_reference,
add_adjudication, ValidationState()) return a NEW state with every dependent field reset correctly and never change
their arguments, so a refused operation leaves the caller's state exactly as it was.
"""
from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType

from .engine import Profile, analyze, analyze_many
from .export import (ReviewExportError, ReviewExportIncomplete, ReviewExportLocked, export, export_adjudication,
                     export_review, export_validation, key_path_for, review_privacy_items, review_privacy_preview,
                     reviewer_names, reviewer_paths)
from .pipeline import guard_incomplete, prepare_reports, run_summary
from .research import inter_rater, learn_weights, review_sample, sampling_design, sha256_file, validate
from .transact import key_location_warnings

# column roles of a spreadsheet mapping (the GUI's ROLES adds the labels shown to the user)
MAPPING_ROLES = ("MRN", "Report text", "Accession", "Report date", "Exam")
REVIEW_PER_CLASS = MappingProxyType({"Likely": 50, "Possible": 50, "Unlikely": 100})   # read-only


class ServiceError(Exception):
    """Base class; str(e) is the user-facing message."""
    code = "error"


class InputError(ServiceError):
    code = "input"


class IntegrityError(ServiceError):
    code = "integrity"


class RefusedError(ServiceError):
    code = "refused"
    warning = ""            # a warning the caller shows before the refusal (labels: unverified design)


class FileLockedError(ServiceError):
    code = "locked"


class OperationFailedError(ServiceError):
    code = "failed"


class IncompleteError(ServiceError):
    code = "incomplete"


class CancelledError(ServiceError):
    code = "cancelled"


def _name(path) -> str:
    """A file named in a message: its file name only, never the folders (they can hold patient names)."""
    return Path(str(path)).name or "the file"


def _states(labels):
    return {"labels": dict(labels), "indeterminate": set(), "conflicting": set(), "unrecognised": set(),
            "repeated": 0}


def describe_filters(f) -> str:
    if not f:
        return ""
    parts = []
    if f.get("date_from") or f.get("date_to"):
        parts.append(f"dated {f.get('date_from') or '…'} to {f.get('date_to') or '…'}")
    if f.get("exam_contains"):
        parts.append(f"exam contains {f['exam_contains']}")
    return "; ".join(parts)


def safe_filename(name: str) -> str:
    return "".join(c for c in name if c not in '<>:"/\\|?*').strip() or "profile"


# --------------------------------------------------------------------------- analysis
@dataclass
class RunResult:
    results: list
    run_info: dict
    summary: list
    problems: list = field(default_factory=list)
    sources: list = field(default_factory=list)     # several inputs: one record per input (provenance)


def run_analysis(profile, src, is_table, mapping, sheet, out, include_text, opts, extra_profiles=(),
                 patient_folders=False, progress=None, stage=None, cancel=None) -> RunResult:
    """Read the input, analyse every report with the profile (and any extra profiles), keep partially extracted
    documents out of the negatives, write the Excel results and return what happened. progress(i, n) and
    stage(text) are optional callbacks for the caller's display; cancel() -> True stops at the next safe point
    (between reports, before anything is written) with CancelledError."""
    mode = {"Remove": "remove", "Mark": "mark"}.get(opts["dups"], "keep")
    try:
        try:
            prep = prepare_reports(src, is_table, mapping if is_table else {}, sheet, dup_mode=mode,
                                   patient_folders=patient_folders)
        except (KeyError, ValueError) as e:
            raise InputError(f"The input could not be read as mapped ({type(e).__name__}). Check the column "
                             "mapping and the sheet.") from e
        except OSError as e:
            raise OperationFailedError(f"The input could not be read ({type(e).__name__}).") from e
        run_info = {"Input": src, "Input type": "spreadsheet" if is_table else "folder of files",
                    "Input SHA-256": sha256_file(src), "Sheet": sheet or "",
                    "Column mapping": ", ".join(f"{k} = {v}" for k, v in mapping.items()
                                                if k in MAPPING_ROLES) if is_table else "",
                    "Empty reports skipped": "n/a"}
        if is_table:
            run_info.update({
                "Header row": mapping.get("Header row", 1) or "none",
                "Also searched": ", ".join(mapping.get("Also search", [])) or "none",
                "Columns kept": ", ".join(mapping.get("Keep", [])) or "none",
                "Filters": describe_filters(mapping.get("Filters")) or "none",
                "Empty reports skipped": prep.flow["empty"],
                "Reports excluded by filters": prep.flow["filtered"]})
        return _analyse_prepared(prep, run_info, profile, out, include_text, opts, extra_profiles, progress, stage,
                                 cancel)
    except MemoryError as e:
        raise OperationFailedError(
            "The computer ran out of memory on this file.\n"
            "Close other programs, turn off 'Include report text', or split the sheet and try again.") from e


def _check_cancel(cancel):
    if cancel is not None and cancel():
        raise CancelledError("The analysis was cancelled; no results file was written.")


def _analyse_prepared(prep, run_info, profile, out, include_text, opts, extra_profiles, progress, stage, cancel):
    """Everything after the reports are read: the same for one input and for several."""
    stage = stage or (lambda _t: None)
    reports, removed, flow = prep.reports, prep.removed, prep.flow
    if not reports:
        raise InputError("No reports could be analysed in the selected input."
                         + (f"\n{len(prep.problems)} document(s) could not be read (scanned, empty, "
                            "password-protected or failed)." if prep.problems else ""))
    _check_cancel(cancel)

    def prog(i, n):
        _check_cancel(cancel)
        if progress:
            progress(i, n)
    results = analyze_many(reports, profile, prog)
    for k, xp in enumerate(extra_profiles, 1):
        _check_cancel(cancel)
        stage(f"Running extra profile {k} of {len(extra_profiles)}: {xp.name}…")
        for r, rep in zip(results, reports):
            x = analyze(rep[2], xp)
            r.others[xp.name] = {"class": x.classification, "score": x.score}
    results, inc_info = guard_incomplete(results, prep.problems)
    prep.info.update(inc_info)
    flow["unreadable"] = len(prep.problems)
    _check_cancel(cancel)                       # last safe point: nothing has been written yet
    stage("Writing Excel file…")
    run_info.update(prep.info)
    run_info["Duplicate policy (research analyses)"] = opts.get("policy", "exclude_confirmed")
    try:
        export(results, profile, out, include_text=include_text, run_info=run_info, removed=removed, flow=flow,
               problems=prep.problems, deid=opts["deid"], pseudonymize=opts.get("pseudo", False),
               stable_pct=opts["stable_pct"], followup=opts["followup"])
    except PermissionError as e:
        raise FileLockedError(f"Cannot write {_name(out)}.\nIs the file open in Excel? Close it and try again.") \
            from e
    except OSError as e:
        raise OperationFailedError(f"Cannot write {_name(out)} ({type(e).__name__}). Check the free space and the "
                                   "folder, then try again.") from e
    return RunResult(results, run_info, run_summary(results, flow, prep.problems, removed), prep.problems)


# --------------------------------------------------------------------------- several inputs
@dataclass
class InputSpec:
    """One input of a multi-input analysis: a spreadsheet (with its column mapping) or a folder of documents."""
    path: str
    is_table: bool
    mapping: dict = field(default_factory=dict)
    sheet: str | None = None
    patient_folders: bool = False
    label: str = ""                 # how the input is named in the results (default: its file / folder name)


SOURCE_COL = "Source input"


def run_analysis_inputs(profile, inputs, out, include_text, opts, extra_profiles=(), progress=None, stage=None,
                        cancel=None) -> RunResult:
    """Several spreadsheets and/or folders analysed as ONE cohort. Each input is read exactly as a single input
    would be (its own mapping, date reading and filters); every report keeps the input it came from (column
    "Source input"); duplicates are then detected across ALL inputs with the existing duplicate rules
    (followup.apply_duplicates), so the same report delivered by two sources is caught. No new rule."""
    from .followup import apply_duplicates
    from .pipeline import Prepared
    if not inputs:
        raise InputError("Choose at least one input.")
    labels = []
    for i, spec in enumerate(inputs, 1):
        lab = spec.label or _name(spec.path)
        if lab in labels:
            lab = f"{lab} ({i})"
        labels.append(lab)
    mode = {"Remove": "remove", "Mark": "mark"}.get(opts["dups"], "keep")
    reports, problems, info, sources = [], [], {}, []
    flow = {"rows": 0, "empty": 0, "filtered": 0, "unreadable": 0}
    stage_ = stage or (lambda _t: None)
    try:
        for spec, lab in zip(inputs, labels):
            _check_cancel(cancel)
            stage_(f"Reading {lab}…")
            try:
                prep = prepare_reports(spec.path, spec.is_table, spec.mapping if spec.is_table else {}, spec.sheet,
                                       dup_mode="keep", patient_folders=spec.patient_folders)
            except (KeyError, ValueError) as e:
                raise InputError(f"{lab} could not be read as mapped ({type(e).__name__}). Check its column "
                                 "mapping and sheet.") from e
            except OSError as e:
                raise OperationFailedError(f"{lab} could not be read ({type(e).__name__}).") from e
            for rep in prep.reports:
                rep[3][SOURCE_COL] = lab
            for pr in prep.problems:
                pr[SOURCE_COL] = lab
            reports += prep.reports
            problems += prep.problems
            for k in flow:
                flow[k] += prep.flow.get(k, 0)
            for k, v in prep.info.items():
                if k != "Duplicate reports":
                    info[f"{lab}: {k}"] = v
            sources.append({"label": lab, "file": _name(spec.path),
                            "type": "spreadsheet" if spec.is_table else "folder of files",
                            "sha256": sha256_file(spec.path), "reports": len(prep.reports),
                            "unreadable": len(prep.problems),
                            "mapping": {k: v for k, v in spec.mapping.items() if k in MAPPING_ROLES}
                            if spec.is_table else {}})
        reports, removed, dup_counts = apply_duplicates(reports, mode)
        info["Duplicate reports (across all inputs)"] = (
            f"{mode}: " + (", ".join(f"{v} × {k}" for k, v in dup_counts.items()) or "none found")
        ) if mode != "keep" else "not checked"
        run_info = {"Input": "; ".join(labels), "Input type": "several inputs", "Inputs": len(inputs),
                    "Input SHA-256": "; ".join(f"{x['label']}={x['sha256']}" for x in sources),
                    "Sheet": "", "Column mapping": " | ".join(
                        f"{x['label']}: " + ", ".join(f"{k} = {v}" for k, v in x["mapping"].items())
                        for x in sources if x["mapping"]) or "",
                    "Empty reports skipped": flow["empty"], "Reports excluded by filters": flow["filtered"]}
        res = _analyse_prepared(Prepared(reports, removed, problems, flow, info), run_info, profile, out,
                                include_text, opts, extra_profiles, progress, stage, cancel)
    except MemoryError as e:
        raise OperationFailedError(
            "The computer ran out of memory on these inputs.\n"
            "Close other programs, turn off 'Include report text', or split the inputs and try again.") from e
    res.sources = sources
    return res


# --------------------------------------------------------------------------- review sample
@dataclass
class ReviewPlan:
    sample: list
    design: dict
    unit: str
    seed: int
    deid: bool
    preview: dict
    privacy_items: list


def plan_review_sample(results, policy, review_deid=True, seed=None) -> ReviewPlan:
    """The blinded, stratified sample and the privacy check of the text reviewers would see. Nothing is
    written. A new random seed is drawn unless one is given; it is recorded in the design (key file)."""
    if not results:
        raise InputError("Run an analysis first (Import & Process).")
    has_mrn = any(str(r.meta.get("MRN") or "").strip() for r in results)
    unit = "patient" if has_mrn else "report"
    if seed is None:
        seed = secrets.randbelow(10 ** 9)
    sample = review_sample(results, REVIEW_PER_CLASS, seed=seed, unit=unit, policy=policy)
    design = sampling_design(results, sample, REVIEW_PER_CLASS, seed, unit, policy)
    deid = bool(review_deid)
    pv = review_privacy_preview(sample, results, policy, unit, deid)
    items = review_privacy_items(sample, results, policy, unit, deid)
    return ReviewPlan(sample, design, unit, seed, deid, pv, items)


@dataclass
class ReviewFiles:
    names: list
    workbooks: list
    key_path: Path
    key_warnings: list
    existing: list


def review_sample_files(path, reviewers_text, key_dir=None) -> ReviewFiles:
    """Reviewer names (one workbook each), the workbook and key paths, warnings about the key location and the
    files that already exist. Nothing is written."""
    try:
        names = reviewer_names([x for x in str(reviewers_text).split(",") if x.strip()] or [""])
    except ReviewExportError as e:
        raise InputError(str(e)) from e
    wbs = reviewer_paths(path, names)
    kp = key_path_for(path, key_dir or None)
    return ReviewFiles(names, wbs, kp, key_location_warnings(kp, path),
                       [x.name for x in (*wbs, kp) if x.exists()])


def create_review_sample(plan: ReviewPlan, path, results, policy, profile, files: ReviewFiles, privacy,
                         overwrite=False):
    """Write one workbook per reviewer and the key file through the transactional export. privacy is the
    passage-level decision record (required when plan.privacy_items is not empty). overwrite must be True to
    replace existing files (they are kept in the recovery area, never deleted)."""
    if privacy is None:
        raise InputError("The privacy review was not completed; nothing was written.")
    if files.existing and not overwrite:
        raise RefusedError("These files already exist: " + ", ".join(files.existing)
                           + ". Choose another name, or allow replacing them.")
    try:
        return export_review(plan.sample, path, plan.design, results, policy, profile=profile, deid=plan.deid,
                             overwrite=bool(files.existing), key_path=files.key_path, reviewers=files.names,
                             privacy_review=privacy)
    except ReviewExportLocked as e:
        raise FileLockedError(str(e)) from e
    except ReviewExportIncomplete as e:
        raise IncompleteError(str(e)) from e
    except ReviewExportError as e:
        cls = OperationFailedError if isinstance(e.__cause__, OSError) else RefusedError
        raise cls(str(e)) from e


# --------------------------------------------------------------------------- label files
def label_file_meta(path) -> dict:
    """Identity rows of a reviewer workbook's About sheet (Design ID, mapping digest, row-integrity version,
    copy ID, reviewer). Empty strings for a CSV or a workbook without them."""
    from .research import COPY_ID, MAPPING_DIGEST, REVIEWER, ROW_INTEGRITY
    meta = {"Design ID": "", MAPPING_DIGEST: "", ROW_INTEGRITY: "", COPY_ID: "", REVIEWER: ""}
    try:                                    # as in 1.9: any problem reading the About sheet = no identity rows
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=True)
        try:
            if "About" in wb.sheetnames:
                for row in wb["About"].iter_rows(values_only=True):
                    if row and row[0] in meta:
                        meta[row[0]] = str(row[1] or "") if row[0] in (COPY_ID, REVIEWER) else str(row[1])
        finally:
            wb.close()                      # read-only workbooks keep the file open on Windows
    except Exception:                       # noqa: BLE001 - CSV or another workbook: no identity rows
        pass
    return meta


def labels_workbook_info(path, header, rows, id_col, meta) -> dict:
    """What the label import needs to verify the workbook: its Design ID, mapping digest, row-integrity version,
    (Review ID, row check) of EVERY row of the chosen sheet (labelled or not) and the reviewer's notes by ID."""
    from .ingest import _fmt
    from .research import COPY_ID, MAPPING_DIGEST, REVIEWER, ROW_INTEGRITY, norm_id, workbook_rows
    ii = header.index(id_col)
    low = [h.lower() for h in header]
    ni = next((i for i, h in enumerate(low) if h == "reviewer notes"), None)
    wrows = workbook_rows(header, rows, id_col)
    notes = {norm_id(_fmt(r[ii])): _fmt(r[ni]) for r in rows
             if ni is not None and ii < len(r) and ni < len(r) and r[ii] not in (None, "") and r[ni]}
    try:
        sha = sha256_file(path)
    except OSError:
        sha = ""
    return {"Design ID": meta.get("Design ID", ""), MAPPING_DIGEST: meta.get(MAPPING_DIGEST, ""),
            "ids": [a for a, _t in wrows], "rows": wrows, ROW_INTEGRITY: meta.get(ROW_INTEGRITY, ""),
            "notes": notes, COPY_ID: meta.get(COPY_ID, ""), REVIEWER: meta.get(REVIEWER, ""), "sha256": sha}


# --------------------------------------------------------------------------- validation
def profile_guard(profile, results, labels, key, policy) -> dict:
    """1.8.8 F9: a learned profile is never validated on its own training patients. Returns the provenance
    record for the report; raises RefusedError when the labels include training patients."""
    from .research import profile_provenance_status, training_overlap
    if profile is None:
        return {}
    st = profile_provenance_status(profile)
    info = {"Profile provenance": st["text"]}
    if st["status"] == "verified":
        ov = training_overlap(profile, results, labels, key, policy)
        if ov["checked"] and ov["overlap"]:
            raise RefusedError(f"Validation refused; nothing was changed.\n\n{ov['overlap']} of the "
                               f"{ov['validation patients']} patients in these labels were used to "
                               f"learn the profile “{profile.name}”. Validate a learned profile only on "
                               "patients it was not trained on (a separate labelled sample).")
        info["Training / validation overlap"] = ("none (0 shared patients, checked with salted patient hashes)"
                                                 if ov["checked"] else f"not checked: {ov['reason']}")
    elif st["status"] == "unverified":
        info["Training / validation overlap"] = "unknown (unverified learned profile)"
    return info


def needs_key_file(design, workbook) -> bool:
    """True when the label import asks for the key file of the review sample."""
    from .research import DESIGN_ACCIO, MAPPING_DIGEST
    return design == DESIGN_ACCIO or bool((workbook or {}).get(MAPPING_DIGEST))


@dataclass
class LabelsLoaded:
    val: dict
    rater1: dict
    labels: dict
    warning: str = ""          # shown to the user, the labels are still loaded


def load_reviewer_labels(results, policy, profile, labels, key, unknown, design="Unknown", design_id="",
                         workbook=None, states=None, key_path=None) -> LabelsLoaded:
    """Labels of the first (or only) reviewer. A workbook with review codes is accepted only with ITS key file
    (translate_verified); key_path is the key file the user chose, None if none was chosen. Raises InputError or
    IntegrityError (the labels are not loaded) or RefusedError (profile guard). With one reviewer the reference
    standard is that reviewer, and the result says so."""
    from .reference import REF_SINGLE
    from .research import (DESIGN_ACCIO, MAPPING_DIGEST, KeyMismatchError, provenance, read_design,
                           translate_states, translate_verified)
    workbook = workbook or {}
    coded = bool(workbook.get(MAPPING_DIGEST))
    prov, key_design, warning = None, None, ""
    if design == DESIGN_ACCIO or coded:
        if not key_path:
            if coded:
                raise InputError("This reviewer workbook shows review codes (RV-…). Its key file is needed to "
                                 "know which patient each code is; choose the key file saved with it.")
            prov = {"verified": False, "reasons": ["no key file given"]}
        else:
            try:
                d = read_design(key_path)
            except Exception as e:     # noqa: BLE001 - unreadable key: refused when codes need it
                if coded:
                    raise IntegrityError(f"The key file could not be read ({type(e).__name__}).") from e
                d = None
                prov = {"verified": False, "reasons": [f"key file could not be read ({type(e).__name__})"]}
            if d is not None:
                try:
                    labels = translate_verified(labels, d, {**workbook, "Design ID": design_id})
                    states = translate_states(states, d, {**workbook, "Design ID": design_id}) if states else None
                except KeyMismatchError as e:
                    raise IntegrityError(f"{e}") from e
                key_design = d
                prov = provenance(d, results, policy, labels, design_id, states)
        if design == DESIGN_ACCIO and not prov["verified"]:
            warning = ("The labels could not be verified as Accio's review sample of this analysis:\n\n• "
                       + "\n• ".join(prov["reasons"]) + "\n\nResults will be shown unweighted (labelled cases only).")
        if design != DESIGN_ACCIO:
            prov = None
    if states is None:
        states = _states(labels)
    try:
        pinfo = profile_guard(profile, results, labels, key, policy)
    except RefusedError as e:
        e.warning = warning                 # 1.9 showed the unverified-design warning before the refusal
        raise
    val = validate(results, labels, key, policy, design, prov, states=states)
    val["profile provenance"] = pinfo
    val["unknown"] = unknown
    val["reference"] = {"Reference standard": REF_SINGLE}
    rater1 = {"key": key, "key_design": key_design, "design_id": design_id, "coded": coded, "workbook": workbook,
              "states": states or _states(labels), "design": design, "prov": prov}
    return LabelsLoaded(val, rater1, labels, warning)


@dataclass
class SecondReviewer:
    inter_rater: dict
    states: dict


NOT_CHOSEN = "NOT CHOSEN - choose it (Reference standard…) before saving the validation report"


def load_second_reviewer(results, policy, rater1, val, labels, key, design_id="", workbook=None,
                         states=None) -> SecondReviewer:
    """Second reviewer: accepted only through the same verified identity path as reviewer 1 (same key file,
    same Design ID and review mapping), compared over the design's review units by internal ID. Raises
    InputError or IntegrityError; nothing is changed then. The caller must set the reference to NOT_CHOSEN."""
    from .research import (KeyMismatchError, MAPPING_DIGEST, duplicate_submission, norm_id, rater_agreement,
                           translate_states)
    if not rater1 or not val:
        raise InputError("Load the first reviewer's labels first.")
    workbook = workbook or {}
    if key != rater1["key"]:
        raise InputError(f"Match both reviewers by the same identifier ({rater1['key']}).")
    states = states or _states(labels)
    coded2 = bool(workbook.get(MAPPING_DIGEST))
    if rater1["coded"] != coded2:
        raise IntegrityError("One workbook shows review codes and the other does not: they are not two copies of "
                             "the same review sample.")
    why = duplicate_submission(rater1.get("workbook") or {}, workbook)
    if why:
        raise IntegrityError(why)
    if (rater1["design_id"] or design_id) and design_id != rater1["design_id"]:
        raise IntegrityError(f"The second workbook belongs to design {design_id or '(none)'}, the first to "
                             f"{rater1['design_id'] or '(none)'}.")
    ids2 = [norm_id(x) for x in workbook.get("ids", [])]
    if len(ids2) != len(set(ids2)):
        raise IntegrityError("The second workbook lists a review ID more than once.")
    if rater1["key_design"] is not None:
        try:                               # the key of reviewer 1 must also be the key of this workbook
            states = translate_states(states, rater1["key_design"], {**workbook, "Design ID": design_id})
        except KeyMismatchError as e:
            raise IntegrityError(str(e)) from e
        units = list(rater1["key_design"].get("sampled", []))
    elif rater1["coded"]:
        raise IntegrityError("The first reviewer's labels were loaded without a verified key file.")
    else:                                  # legacy MRN workbooks: the units are the IDs listed in both
        ids1 = [norm_id(x) for x in rater1["workbook"].get("ids", [])]
        if set(ids1) != set(ids2):
            raise IntegrityError(f"The two workbooks list different review IDs ({len(set(ids1) - set(ids2))} only "
                                 f"in the first, {len(set(ids2) - set(ids1))} only in the second).")
        units = ids1 or sorted(set(rater1["states"]["labels"]) | set(states["labels"]))
    ag = rater_agreement(rater1["states"], states, units)
    old = inter_rater(results, rater1["states"]["labels"], states["labels"], key, policy)
    ag["accio"] = {k: v for k, v in old.items() if k.startswith("Accio")}
    ag["notes2"], ag["notes1"] = workbook.get("notes", {}), (rater1["workbook"] or {}).get("notes", {})
    return SecondReviewer(ag, states)


def apply_reference(choice, results, policy, profile, val, rater1, rater2_states=None, adjudication=None,
                    adjudication_id=None):
    """Recompute validation against the chosen reference standard (reference.py rules). Returns (val, labels).
    Raises InputError when the reference cannot be formed (e.g. adjudicated reference without an adjudication),
    RefusedError from the profile guard."""
    from .reference import REF_ADJ, reference_states, reference_table
    from .research import DESIGN_ACCIO, provenance
    if not rater1:
        raise InputError("Load the reviewers' labels first.")
    ag = (val or {}).get("inter_rater")
    table = reference_table(ag, adjudication) if ag and "per_unit" in ag else None
    try:
        st, disc = reference_states(choice, rater1["states"], rater2_states, table, bool(adjudication))
    except ValueError as e:
        raise InputError(str(e)) from e
    labels = dict(st["labels"])
    pinfo = profile_guard(profile, results, labels, rater1["key"], policy)
    prov = rater1.get("prov")
    if rater1.get("key_design") is not None and rater1.get("design") == DESIGN_ACCIO:
        prov = provenance(rater1["key_design"], results, policy, labels, rater1["design_id"], st)
    new = validate(results, labels, rater1["key"], policy, rater1.get("design", "Unknown"), prov, states=st)
    new["unknown"] = (val or {}).get("unknown", 0)
    if ag:
        new["inter_rater"] = ag
    if adjudication_id and adjudication and choice == REF_ADJ:    # 1.10 M1: only on the reference it made
        disc["Adjudication ID"] = adjudication_id
    new["reference"], new["reference_table"] = disc, table
    new["profile provenance"] = pinfo
    return new, labels


# --------------------------------------------------------------------------- adjudication
def adjudication_shown_ids(val, rater1):
    """The function mapping internal unit IDs to the review codes the reviewers saw. Raises InputError before
    two reviewers are loaded and IntegrityError when a unit has no review code (internal IDs are never written)."""
    from .research import norm_id, review_codes
    ag = (val or {}).get("inter_rater")
    if not ag or "table" not in ag:
        raise InputError("Load both reviewers first.")
    kd = (rater1 or {}).get("key_design")
    inv = {norm_id(v): k for k, v in review_codes(kd).items()} if kd else None
    if inv is not None and any(norm_id(k) not in inv for k in ag["disagreements"]):
        raise IntegrityError("The adjudication workbook was NOT saved: a review unit has no review code in the key "
                             "file (internal IDs are never written).")
    return (lambda k: inv[norm_id(k)]) if inv is not None else (lambda k: k)


def export_adjudication_workbook(val, rater1, path):
    """Workbook of every unit that needs adjudication (reference.py rules); nothing is decided automatically.
    Returns (export result, number of units, possible identifiers flagged in the copied notes)."""
    from .reference import adjudication_units
    shown = adjudication_shown_ids(val, rater1)
    ag = val["inter_rater"]
    try:
        out = export_adjudication(ag, path, shown, (rater1 or {}).get("design_id", ""), ag.get("notes1"),
                                  ag.get("notes2"), overwrite=True)
    except PermissionError as e:
        raise FileLockedError(f"The adjudication workbook was NOT saved: {_name(path)} is open in another program "
                              "(e.g. Excel). Close it and try again.") from e
    except OSError as e:
        raise OperationFailedError(f"The adjudication workbook was NOT saved ({type(e).__name__}).") from e
    except ReviewExportError as e:
        raise OperationFailedError(f"The adjudication workbook was NOT saved.\n\n{e}") from e
    return out, len(adjudication_units(ag)), getattr(out, "privacy_flags", 0)


def import_adjudication(path, val, rater1):
    """A completed adjudication workbook, verified against what was sent out (all-or-nothing). Returns
    (decisions by internal unit ID, adjudication ID, number decided)."""
    from .reference import ADJ_ID, AdjudicationError, adjudication_units
    from .reference import import_adjudication as _import
    from .research import norm_id, review_codes
    ag = (val or {}).get("inter_rater")
    if not ag or "per_unit" not in ag:
        raise InputError("Load both reviewers first.")
    kd = (rater1 or {}).get("key_design")
    codes = review_codes(kd) if kd else {}
    inv = {norm_id(v): k for k, v in codes.items()}
    expected = [inv.get(norm_id(k), k) if codes else k for k in adjudication_units(ag)]
    try:
        res = _import(path, (rater1 or {}).get("design_id", ""), expected)
    except AdjudicationError as e:
        raise IntegrityError(str(e)) from e
    decisions = {norm_id(codes[c]) if codes else c: v for c, v in res["decisions"].items()}
    return decisions, res[ADJ_ID], sum(v["status"] == "adjudicated" for v in decisions.values())


# --------------------------------------------------------------------------- learning, report
def require_reference(rater2_states, reference_choice, action):
    """With two reviewers nothing is learned or reported until the reference standard is chosen."""
    if rater2_states is not None and not reference_choice:
        if action == "learn":
            raise RefusedError("Choose the reference standard first (Reference standard…): the learned profile "
                               "records which labels it was trained on.")
        raise RefusedError("The validation report was NOT saved.\n\nTwo reviewers are loaded: choose the reference "
                           "standard first (Reference standard…): reviewer 1, reviewer 2, agreed labels only, or the "
                           "adjudicated reference.")


def learn_profile(results, val, labels, profile, policy, profiles_folder, rater1=None, rater2_states=None,
                  reference_choice=None):
    """Fit concept weights from the reference labels and save them as a new profile (the original is unchanged).
    labels are the reference labels in use (never corrected values: corrections are a separate overlay). Returns
    (path, profile dict, summary). Raises RefusedError without a chosen reference (two reviewers), InputError when
    there are no labels or learn_weights refuses them, OperationFailedError when the profile cannot be saved."""
    require_reference(rater2_states, reference_choice, "learn")
    if not val or not labels or profile is None:
        raise InputError("Load expert labels (and choose a profile) first.")
    ref = (val or {}).get("reference", {}).get("Reference standard", "")
    try:
        d, summary = learn_weights(results, labels, val["key"], profile, policy, label_source=ref,
                                   design_id=(rater1 or {}).get("design_id", ""))
    except ValueError as e:
        raise InputError(str(e)) from e
    path = Path(profiles_folder) / (safe_filename(d["name"]) + ".json")
    try:
        Profile.from_dict(d).save(path)
    except PermissionError as e:
        raise FileLockedError(f"The new profile could not be saved: {_name(path)} is in use.") from e
    except OSError as e:
        raise OperationFailedError(f"The new profile could not be saved ({type(e).__name__}).") from e
    return path, d, summary


def save_validation_report(val, profile, path, rater2_states=None, reference_choice=None):
    """The validation report (metrics, reference standard, provenance)."""
    require_reference(rater2_states, reference_choice, "report")
    if not val or not profile:
        raise InputError("Load expert labels first.")
    try:
        export_validation(val, profile, path)
    except PermissionError as e:
        raise FileLockedError("Cannot write the file — is it open in Excel?") from e
    except OSError as e:
        raise OperationFailedError(f"The validation report could not be written ({type(e).__name__}).") from e
    return path


# --------------------------------------------------------------------------- reading a label file
def guess_label_columns(header) -> dict:
    """The columns a label file most likely uses: {"key": "Review ID"|"MRN"|"Accession", "id_col", "label_col"}.
    The same guesses the desktop labels dialog makes."""
    from .research import label_column_problem
    low = [h.lower() for h in header]
    acc = next((h for h, l in zip(header, low) if "accession" in l), None)
    mrn = next((h for h, l in zip(header, low) if "mrn" in l or "patient" in l), None)
    lab = next((h for h, l in zip(header, low) if l.startswith("patient-level reference label")),
               next((h for h, l in zip(header, low) if not label_column_problem(h) and (
                   "label" in l or "reference" in l or "truth" in l or "diagnosis" in l or "outcome" in l)),
                    header[-1] if header else ""))
    rid = next((h for h, l in zip(header, low) if l == "review id"), None)
    return {"key": "Review ID" if rid else "MRN" if mrn else ("Accession" if acc else "MRN"),
            "id_col": rid or mrn or acc or (header[0] if header else ""), "label_col": lab}


def collect_labels(header, rows, id_col, label_col, strict=False) -> dict:
    """Every answer of the chosen columns in its own state (research.collect_label_states). strict: coded
    workbooks accept only 1, 0 and I. Raises InputError for a column that must not be used as the label."""
    from .ingest import _fmt
    from .research import collect_label_states, label_column_problem
    if id_col not in header or label_col not in header:
        raise InputError("Choose the ID column and the label column.")
    why = label_column_problem(label_col)
    if why:
        raise InputError(f"The label column cannot be used: {why}.")
    ii, li = header.index(id_col), header.index(label_col)
    return collect_label_states([((_fmt(r[ii]) if ii < len(r) else ""),
                                  (_fmt(r[li]) if li < len(r) and r[li] is not None else None)) for r in rows],
                                strict=strict)


@dataclass
class LabelFile:
    """A label file as read for import: its sheets, columns, the guessed column choices and identity rows."""
    path: str
    sheets: list
    sheet: str
    header: list
    rows: list
    meta: dict
    guess: dict

    @property
    def coded(self) -> bool:
        from .research import MAPPING_DIGEST
        return bool(self.meta.get(MAPPING_DIGEST))


def read_label_file(path, sheet=None) -> LabelFile:
    """Open a reviewer workbook or label CSV for import (no labels are loaded yet)."""
    from .ingest import _header_names, _table_rows, sheet_names
    try:
        sheets = sheet_names(path)
    except Exception:                       # noqa: BLE001 - a CSV has no sheets
        sheets = []
    if sheet is None:
        sheet = "Patient labels" if "Patient labels" in sheets else (sheets[0] if sheets else "")
    try:
        rows = _table_rows(Path(path), sheet or None)
    except Exception as e:                  # noqa: BLE001 - unreadable spreadsheet
        raise InputError(f"{_name(path)} could not be read as a spreadsheet ({type(e).__name__}).") from e
    header = _header_names(rows[0]) if rows else []
    return LabelFile(str(path), sheets, sheet or "", header, rows[1:], label_file_meta(path), guess_label_columns(header))


def label_vocabulary_for(lf: LabelFile, label_col) -> dict:
    """Legacy (non-coded) files: the words other than 1 / 0 / I and how each would be read. The caller must have
    the user confirm them before the labels are used (1.8.8 F6)."""
    from .ingest import _fmt
    from .research import label_vocabulary
    if lf.coded or label_col not in lf.header:
        return {}
    li = lf.header.index(label_col)
    return label_vocabulary(_fmt(r[li]) for r in lf.rows if li < len(r) and r[li] is not None)


# --------------------------------------------------------------------------- validation state
@dataclass(frozen=True)
class ValidationState:
    """Everything the validation workflow remembers between steps. Never changed in place: each transition
    returns a new state. An empty ValidationState() means no labels are loaded."""
    val: dict | None = None
    rater1: dict | None = None
    labels1: dict | None = None
    rater2_states: dict | None = None
    adjudication: dict | None = None
    adjudication_id: str | None = None
    reference_choice: str | None = None
    ref_labels: dict | None = None

    @property
    def labels_in_use(self):
        """The reference labels learning and reports use: the chosen reference, else reviewer 1's labels."""
        return self.ref_labels or self.labels1

    @property
    def two_reviewers(self) -> bool:
        return self.rater2_states is not None


def first_reviewer(results, policy, profile, labels, key, unknown, design="Unknown", design_id="", workbook=None,
                   states=None, key_path=None):
    """Load reviewer 1. Returns (new ValidationState, warning text or ""). Everything that depended on earlier
    labels is cleared: second reviewer, adjudication AND its ID, chosen reference, reference labels. With one
    reviewer the reference standard is that reviewer (REF_SINGLE). Raises as load_reviewer_labels."""
    from .reference import REF_SINGLE
    got = load_reviewer_labels(results, policy, profile, labels, key, unknown, design, design_id, workbook, states,
                               key_path=key_path)
    return ValidationState(val=got.val, rater1=got.rater1, labels1=got.labels, reference_choice=REF_SINGLE), \
        got.warning


def second_reviewer(state: ValidationState, results, policy, labels, key, design_id="", workbook=None, states=None):
    """Load reviewer 2 and compare. Returns a new state in which the reference standard is NOT chosen (never
    silently reviewer 1) and any earlier adjudication, its ID and reference labels are cleared."""
    got = load_second_reviewer(results, policy, state.rater1, state.val, labels, key, design_id, workbook, states)
    val = dict(state.val)
    val["inter_rater"] = got.inter_rater
    val["reference"] = {"Reference standard": NOT_CHOSEN}
    return ValidationState(val=val, rater1=state.rater1, labels1=state.labels1, rater2_states=got.states)


def choose_reference(state: ValidationState, choice, results, policy, profile) -> ValidationState:
    """Recompute validation against the chosen reference standard; the adjudication ID is attached only to the
    adjudicated reference (apply_reference)."""
    val, labels = apply_reference(choice, results, policy, profile, state.val, state.rater1, state.rater2_states,
                                  state.adjudication, state.adjudication_id)
    return ValidationState(val=val, rater1=state.rater1, labels1=state.labels1, rater2_states=state.rater2_states,
                           adjudication=state.adjudication, adjudication_id=state.adjudication_id,
                           reference_choice=choice, ref_labels=labels)


def add_adjudication(state: ValidationState, path, results, policy, profile):
    """Import a completed adjudication workbook (verified, all-or-nothing). Returns (new state, decided count).
    When a reference standard was already chosen it is recomputed with the adjudication."""
    decisions, adj_id, n = import_adjudication(path, state.val, state.rater1)
    new = ValidationState(val=state.val, rater1=state.rater1, labels1=state.labels1,
                          rater2_states=state.rater2_states, adjudication=decisions, adjudication_id=adj_id,
                          reference_choice=state.reference_choice, ref_labels=state.ref_labels)
    if state.reference_choice and state.two_reviewers:
        new = choose_reference(new, state.reference_choice, results, policy, profile)
    return new, n
