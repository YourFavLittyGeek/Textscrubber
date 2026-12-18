"""Research utilities: patient roll-up, validation statistics, review samples, provenance."""
from __future__ import annotations

import hashlib
import json
import math
import random
import re
from collections import defaultdict
from pathlib import Path

RANK = {"Likely": 2, "Possible": 1, "Unlikely": 0}
POSITIVE_WORDS = {"1", "yes", "y", "true", "t", "positive", "pos", "+", "present", "likely", "caa-ri",
                  "case", "confirmed"}
NEGATIVE_WORDS = {"0", "no", "n", "false", "f", "negative", "neg", "-", "absent", "unlikely", "control",
                  "none"}


# --------------------------------------------------------------------------- #
# Provenance
# --------------------------------------------------------------------------- #
def sha256_file(path, limit_mb=2048) -> str:
    h = hashlib.sha256()
    p = Path(path)
    if p.is_dir():
        for f in sorted(p.rglob("*")):
            if f.is_file():
                h.update(str(f.relative_to(p)).encode())
                h.update(f.read_bytes())
    else:
        with open(p, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
    return h.hexdigest()


def sha256_profile(profile) -> str:
    return hashlib.sha256(json.dumps(profile.to_dict(), sort_keys=True).encode()).hexdigest()


# --------------------------------------------------------------------------- #
# Patient-level roll-up
# --------------------------------------------------------------------------- #
from .dates import date_key  # noqa: E402  (re-exported: one date reader for the whole app)
from .eligibility import DEFAULT_POLICY, EARLIEST, HIGHEST, LATEST, eligible, representative  # noqa: E402


def patient_rollup(results, policy=DEFAULT_POLICY, include_incomplete=False):
    """One row per patient (MRN) over the reports eligible under the duplicate policy (eligibility.py).
    "Patient classification" = highest class across those reports (ever-positive screening); the latest and
    earliest reports' classes are given beside it because they answer different questions."""
    by, shown = defaultdict(list), {}
    for r in eligible(results, policy, include_incomplete):
        raw = r.meta.get("MRN") or NO_MRN + (r.source or r.report_id)
        k = patient_key(r)                       # "001234", "1234" and " 1234 " are one patient
        shown.setdefault(k, raw)
        by[k].append(r)
    rows = []
    for k, rs in by.items():
        mrn = shown[k]
        best = representative(rs, HIGHEST)
        last, first = representative(rs, LATEST), representative(rs, EARLIEST)
        dated = sorted(rs, key=lambda r: date_key(r.meta.get("Report date", "")))
        first_pos = next((r for r in dated if r.classification == "Likely"), None)
        first_any = next((r for r in dated if r.classification != "Unlikely"), None)
        rows.append({
            "MRN": mrn, "Reports": len(rs),
            "Likely reports": sum(r.classification == "Likely" for r in rs),
            "Possible reports": sum(r.classification == "Possible" for r in rs),
            "Patient classification": best.classification, "Max score": best.score,
            "Earliest report class": first.classification if first else "(no readable date)",
            "Latest report class": last.classification if last else "(no readable date)",
            "First Likely date": first_pos.meta.get("Report date", "") if first_pos else "",
            "First Likely accession": first_pos.meta.get("Accession", "") if first_pos else "",
            "First Likely/Possible date": first_any.meta.get("Report date", "") if first_any else "",
        })
    rows.sort(key=lambda d: (-RANK[d["Patient classification"]], -d["Max score"]))
    return rows


# --------------------------------------------------------------------------- #
# Validation statistics
# --------------------------------------------------------------------------- #
def wilson(k, n, z=1.96):
    """Proportion with Wilson 95 % confidence interval."""
    if n == 0:
        return (float("nan"),) * 3
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    m = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return p, max(0.0, c - m), min(1.0, c + m)


INDETERMINATE_WORDS = {"i", "indeterminate", "insufficient", "not enough information", "unknown", "uncertain",
                       "?", "nei", "unclear", "cannot tell"}


def is_indeterminate(v) -> bool:
    return str(v).strip().lower() in INDETERMINATE_WORDS


def parse_label(v):
    s = str(v).strip().lower()
    if s in POSITIVE_WORDS:
        return True
    if s in NEGATIVE_WORDS:
        return False
    return None


def metrics(pairs):
    """pairs: list of (predicted_bool, truth_bool)."""
    tp = sum(p and t for p, t in pairs)
    fp = sum(p and not t for p, t in pairs)
    fn = sum((not p) and t for p, t in pairs)
    tn = sum((not p) and (not t) for p, t in pairs)
    n = tp + fp + fn + tn
    out = {"TP": tp, "FP": fp, "FN": fn, "TN": tn, "N": n,
           "Sensitivity": wilson(tp, tp + fn), "Specificity": wilson(tn, tn + fp),
           "PPV": wilson(tp, tp + fp), "NPV": wilson(tn, tn + fn), "Accuracy": wilson(tp + tn, n)}
    prec, rec = out["PPV"][0], out["Sensitivity"][0]
    out["F1"] = (2 * prec * rec / (prec + rec)) if prec + rec and not math.isnan(prec + rec) else float("nan")
    # Cohen's kappa
    if n:
        po = (tp + tn) / n
        pe = ((tp + fp) * (tp + fn) + (fn + tn) * (fp + tn)) / (n * n)
        out["Kappa"] = (po - pe) / (1 - pe) if pe != 1 else float("nan")
    else:
        out["Kappa"] = float("nan")
    return out


NO_MRN = "(no MRN) "


def patient_key(r) -> str:
    """Identity used to group reports into patients. The normalised MRN when there is one; otherwise the
    report's own source (file path or spreadsheet row), so a report without an MRN is its own unit and is never
    merged with another unknown patient. Shown with the "(no MRN)" prefix in exports."""
    mrn = str(r.meta.get("MRN") or "").strip()
    return norm_id(mrn) if mrn else NO_MRN + (r.source or r.report_id)


def norm_id(v) -> str:
    """Identifiers compared as text, ignoring spaces and the leading zeros Excel drops from numbers
    (label file "1234" must match report MRN "001234")."""
    s = str(v or "").strip()
    return s.lstrip("0") or s if s.isdigit() else s.upper()


REVIEW_ID = "Review ID"
REPORT_PREFIX = "R:"


def review_id(r, unit) -> str:
    """Stable identifier written in the review sample. Patient unit: the normalised MRN, or for a report
    without an MRN "(no MRN) <source>" (that report is its own patient, never merged). Report unit: "R:<source>"."""
    return REPORT_PREFIX + (r.source or r.report_id) if unit == "report" else patient_key(r)


def review_units(results):
    """{norm_id(review id): result} for every patient unit (highest-ranked report) AND every report unit, over
    already-eligible results. Patient ids and "R:" report ids cannot collide."""
    out, by = {}, defaultdict(list)
    for r in results:
        by[patient_key(r)].append(r)
        out[norm_id(review_id(r, "report"))] = r
    for k, rs in by.items():
        out[norm_id(k)] = representative(rs, HIGHEST)
    return out


def match_labels(results, labels, key, policy=DEFAULT_POLICY):
    """labels: {key_value: bool}. key: 'MRN' or 'Accession'. Returns list of (result, truth).

    With key 'MRN' a label describes the PATIENT, so each patient is counted once, using their
    highest-ranked report. (Earlier versions gave every report of the patient the patient's label: a
    CAA-ri patient with four earlier normal scans counted as four false negatives.)"""
    lab = {norm_id(k): v for k, v in labels.items()}
    results = eligible(results, policy)
    if key == REVIEW_ID:
        units = review_units(results)
        return [(units[k], v) for k, v in lab.items() if k in units]
    if key == "MRN":
        by = defaultdict(list)
        for r in results:
            if patient_key(r) in lab:
                by[patient_key(r)].append(r)
        return [(representative(rs, HIGHEST), lab[k]) for k, rs in by.items()]
    out, seen = [], set()
    for r in results:
        k = norm_id(r.meta.get(key))
        if k and k in lab and k not in seen:     # one row per label: a label is never counted twice
            seen.add(k)
            out.append((r, lab[k]))
    return out


# How the labelled cases were chosen. Only a sample whose inclusion probabilities are known (Accio's own
# stratified review sample, drawn from this same run and policy) can be re-weighted to the cohort.
DESIGN_ACCIO = "Accio stratified review sample (this run)"
DESIGN_WEIGHTED = "design-weighted (inverse inclusion probability, complete labels)"
NONRESPONSE_ADJUSTED = "nonresponse-adjusted (labelled cases re-weighted within stratum)"
DESIGNS = (DESIGN_ACCIO, "External probability sample", "Consecutive cohort", "Expert-reviewed cohort",
           "Convenience sample", "Unknown")


def label_column_problem(header) -> str:
    """'' if the column may hold reference labels; else why not. Report annotations in a longitudinal review
    workbook are per-report notes and must never become the patient-level reference label."""
    h = str(header or "").lower()
    if h.startswith("report annotation"):
        return ("this is the optional per-report annotation column; use the patient-level reference label on "
                "the 'Patient labels' sheet")
    return ""


STRICT_CODES = {"1": True, "0": False}       # 1.8.8 F6: the only answers a coded (Accio) workbook accepts, plus I


def strict_label(raw):
    """True / False / "I" / None for one answer in a coded reviewer workbook: only 1, 0 or I (any case)."""
    s = str(raw).strip()
    if s in STRICT_CODES:
        return STRICT_CODES[s]
    return "I" if s.upper() == "I" else None


def label_vocabulary(values) -> dict:
    """For a legacy (non-coded) label file: every answer that is NOT 1, 0 or I, with what it would be read as and
    how often - shown to the user for explicit confirmation before such words are used (1.8.8 F6)."""
    out = {}
    for raw in values:
        if raw is None or str(raw).strip() == "" or strict_label(raw) is not None:
            continue
        s = str(raw).strip().lower()
        v = parse_label(s)
        meaning = "Positive" if v is True else "Negative" if v is False else (
            "Indeterminate" if is_indeterminate(s) else "Not recognised (left out)")
        key = (s, meaning)
        out[key] = out.get(key, 0) + 1
    return out


def collect_label_states(pairs, strict=False):
    """Every reviewer answer kept in its own state, by normalised ID (norm_id):
    labels {id: True/False} (positive / negative), indeterminate {ids}, conflicting {ids} (labelled both ways, or
    indeterminate AND 1/0), unrecognised {ids} (an answer that is none of these) and the number of repeated IDs.
    Nothing is guessed and nothing is folded into another state. IDs with an empty answer are not listed: they
    are MISSING, which only the list of review units can tell (see rater_agreement / verify_design).
    strict=True (coded Accio workbooks, 1.8.8 F6): only 1, 0 and I are answers; any other word ('none', '-',
    'likely', 'control', ...) is unrecognised, never guessed."""
    labels, conflict, unknown, repeated, indeterminate = {}, set(), set(), 0, set()
    for k, raw in pairs:
        k = norm_id(k)
        if not k or raw is None or str(raw).strip() == "":
            continue
        if strict:
            sv = strict_label(raw)
            v = sv if isinstance(sv, bool) else None
        else:
            v = parse_label(raw)
        if v is None:
            if (strict_label(raw) == "I") if strict else is_indeterminate(raw):
                indeterminate.add(k)
            else:
                unknown.add(k)
            continue
        if k in labels:
            repeated += 1
            if labels[k] != v:
                conflict.add(k)
        labels[k] = v
    conflict |= indeterminate & set(labels)
    for k in conflict:
        labels.pop(k, None)
    return {"labels": labels, "indeterminate": indeterminate - conflict, "conflicting": conflict,
            "unrecognised": unknown - conflict - set(labels) - indeterminate, "repeated": repeated}


def collect_labels(pairs):
    """pairs: (id, raw label). Returns (labels, info): ids normalised (norm_id); an id labelled both positive
    and negative is left out (never guessed); unrecognised / indeterminate labels are counted, never negative."""
    labels, conflict, unknown, repeated, indeterminate = {}, set(), 0, 0, set()
    for k, raw in pairs:
        k = norm_id(k)
        if not k or raw is None or str(raw).strip() == "":
            continue
        v = parse_label(raw)
        if v is None:
            if is_indeterminate(raw):
                indeterminate.add(k)
            else:
                unknown += 1
            continue
        if k in labels:
            repeated += 1
            if labels[k] != v:
                conflict.add(k)
        labels[k] = v
    # an id marked indeterminate AND given a 1/0 elsewhere is a conflict too
    conflict |= indeterminate & set(labels)
    for k in conflict:
        labels.pop(k, None)
    return labels, {"unrecognised": unknown, "conflicting": len(conflict), "repeated": repeated,
                    "indeterminate": len(indeterminate - conflict)}


def sampling_design(results, sample, per_class, seed, unit, policy=DEFAULT_POLICY):
    """Provenance of a review sample: unit, strata, eligible and sampled counts, inclusion probabilities."""
    from datetime import datetime
    from .eligibility import POLICY_TEXT
    elig = eligible(results, policy)
    if unit == "patient":
        by = defaultdict(list)
        for r in elig:
            by[patient_key(r)].append(r)
        pool = [representative(rs, HIGHEST).classification for rs in by.values()]
    else:
        pool = [r.classification for r in elig]
    rows = []
    for c in RANK:
        n_el = sum(1 for x in pool if x == c)
        n_s = sum(1 for r in sample if r.classification == c)
        rows.append({"Stratum (Accio class)": c, "Eligible": n_el, "Requested": (per_class or {}).get(c, 0),
                     "Sampled": n_s, "Inclusion probability": (n_s / n_el) if n_el else None,
                     "Sampling weight": (n_el / n_s) if n_s else None})
    import uuid
    d = {"Design ID": uuid.uuid4().hex[:12].upper(),
            "Cohort fingerprint": cohort_fingerprint(results, unit, policy),
            "Policy": policy, "Unit": unit,
            "Sampling method": "stratified simple random sample without replacement, by Accio class",
            "Sampling unit": "patient (highest-ranked eligible report)" if unit == "patient" else "report",
            "Random seed": seed, "Sampled on": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "Duplicate policy": f"{policy} ({POLICY_TEXT[policy]})",
            "Eligibility": "analysed reports; incomplete extractions excluded", "strata": rows,
            "sampled": [review_id(r, unit) for r in sample]}
    d[DESIGN_DIGEST] = design_digest(d)
    return d


def cohort_fingerprint(results, unit, policy=DEFAULT_POLICY) -> str:
    """SHA-256 over the sampling frame: every eligible unit's review id and Accio class. Equal fingerprints mean
    the same units in the same strata, i.e. the inclusion probabilities recorded at sampling still apply."""
    import hashlib
    elig = eligible(results, policy)
    if unit == "patient":
        by = defaultdict(list)
        for r in elig:
            by[patient_key(r)].append(r)
        frame = sorted(f"{k}\t{representative(rs, HIGHEST).classification}" for k, rs in by.items())
    else:
        frame = sorted(f"{review_id(r, 'report')}\t{r.classification}" for r in elig)
    return hashlib.sha256("\n".join([unit, policy] + frame).encode("utf-8")).hexdigest()[:16].upper()


def read_design(key_path):
    """The 'Sampling design' sheet of a review sample's key file, as written by export_review."""
    from openpyxl import load_workbook
    wb = load_workbook(key_path, read_only=True)
    try:
        return _read_design(wb)
    finally:
        wb.close()          # read-only workbooks keep the file open (blocks renames on Windows)


def _read_design(wb):
    if "Sampling design" not in wb.sheetnames:
        raise ValueError("This key file has no 'Sampling design' sheet (made before 1.8.2?).")
    d, sampled, strata, head = {}, [], [], None
    for row in wb["Sampling design"].iter_rows(values_only=True):
        if not row or row[0] is None:
            continue
        if row[0] == "Sampled review ID":
            sampled.append(str(row[1]))
        elif row[0] == "Stratum (Accio class)":
            head = [str(h) for h in row if h is not None]
        elif head and row[0] in RANK:
            strata.append({h: (None if v in (None, "—") else v) for h, v in zip(head, row)})
        elif len(row) > 1 and row[1] is not None:
            d.setdefault(str(row[0]), str(row[1]))
    d["sampled"], d["strata"] = sampled, strata
    d["crosswalk"], d["crosswalk_rows"] = {}, []
    if "Crosswalk" in wb.sheetnames:
        rows = list(wb["Crosswalk"].iter_rows(values_only=True))
        head = [str(h) for h in rows[0]] if rows else []
        for row in rows[1:]:
            d["crosswalk_rows"].append({h: ("" if v is None else str(v)) for h, v in zip(head, row)})
        for row in rows[1:]:
            shown, internal = row[0], row[1]
            if shown and internal and not row[3]:          # patient rows; report rows carry a Report ID shown
                d["crosswalk"][norm_id(shown)] = str(internal)
            elif shown and internal and row[3] == shown:   # report-level sample: one row per report
                d["crosswalk"][norm_id(shown)] = str(internal)
    d["copies"], d["copies_rows"] = {}, []
    if COPIES_SHEET in wb.sheetnames:                    # 1.8.8 F2: one row per (reviewer copy, review unit)
        rows = list(wb[COPIES_SHEET].iter_rows(values_only=True))
        head = [str(h) for h in rows[0]] if rows else []
        for row in rows[1:]:
            r = {h: ("" if v is None else str(v)) for h, v in zip(head, row)}
            if not r.get(COPY_ID):
                continue
            d["copies_rows"].append(r)
            c = d["copies"].setdefault(r[COPY_ID], {REVIEWER: r.get(REVIEWER, ""), "tokens": {}})
            c["tokens"][norm_id(r.get("Review ID shown"))] = norm_token(r.get(ROW_CHECK))
    return d


ROW_CHECK = "Row check"
COPY_ID = "Reviewer copy ID"
REVIEWER = "Reviewer"
COPIES_SHEET = "Reviewer copies"
ROW_CHECK_COL = "Row check (do not edit)"
ROW_INTEGRITY = "Row integrity version"
ROW_INTEGRITY_VERSION = "1"
_TOKEN_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"        # no 0/O/1/I: unambiguous when read or typed


def new_row_tokens(n):
    """n distinct random row check codes like 'K7QF-2M9X'. Random (secrets), unrelated to any identifier; they start
    with a letter so spreadsheets never turn them into numbers or dates. Purpose: detect ACCIDENTAL separation of a
    Review ID from its row (single-column sort, swapped or copied cells). Not a cryptographic signature."""
    import secrets
    out = set()
    while len(out) < n:
        t = secrets.choice(_TOKEN_ALPHABET[:24]) + "".join(secrets.choice(_TOKEN_ALPHABET) for _ in range(7))
        out.add(t[:4] + "-" + t[4:])
    return list(out)


def norm_token(v) -> str:
    return str(v or "").strip().upper()


def review_tokens(design, copy_id):
    """{normalised review code: row check code} of one reviewer copy (1.8.8 keys); {} if the key has no such copy."""
    return dict((design.get("copies") or {}).get(str(copy_id or ""), {}).get("tokens", {}))


def workbook_rows(header, rows, id_col):
    """(Review ID, row check) for EVERY row of a label sheet that has an ID, read from the same row. The row check
    is None for every row when the sheet has no row-check column (older workbooks)."""
    from .ingest import _fmt
    ii = header.index(id_col)
    ti = next((i for i, h in enumerate(header) if str(h or "").strip().lower().startswith("row check")), None)
    out = []
    for r in rows:
        if ii < len(r) and r[ii] not in (None, "") and _fmt(r[ii]):
            out.append((_fmt(r[ii]), (_fmt(r[ti]) if ti is not None and ti < len(r) and r[ti] is not None else "")
                        if ti is not None else None))
    return out


def read_review_workbook(path, sheet=None):
    """Identity information of an Accio reviewer workbook, read the way the label import reads it: Design ID,
    mapping digest and row-integrity version (About sheet), and (Review ID, row check) of every row of the label
    sheet. Used by the export's own pair check and by tests; the GUI builds the same dict from the chosen sheet."""
    from openpyxl import load_workbook
    from .ingest import _header_names
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        about = {r[0]: r[1] for r in wb["About"].iter_rows(values_only=True) if r and r[0]} \
            if "About" in wb.sheetnames else {}
        ws = wb[sheet] if sheet else wb.worksheets[0]
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
    finally:
        wb.close()
    header = _header_names(rows[0]) if rows else []
    if REVIEW_ID not in header:
        raise ValueError("the label sheet has no 'Review ID' column")
    pairs = workbook_rows(header, rows[1:], REVIEW_ID)
    return {"Design ID": str(about.get("Design ID") or ""), MAPPING_DIGEST: str(about.get(MAPPING_DIGEST) or ""),
            ROW_INTEGRITY: str(about.get(ROW_INTEGRITY) or ""), COPY_ID: str(about.get(COPY_ID) or ""),
            REVIEWER: str(about.get(REVIEWER) or ""), "ids": [a for a, _ in pairs], "rows": pairs}


def duplicate_submission(first, second):
    """Why the second reviewer's workbook cannot be counted as an independent second review of the first (1.8.8
    F2), or "" if it can. Identical labels from two different reviewer copies are allowed (real agreement); the
    same file, the same reviewer copy or the same named reviewer is not."""
    a, b = first.get("sha256") or "", second.get("sha256") or ""
    if a and a == b:
        return ("The same file was chosen for both reviewers (identical contents). A second review must be a "
                "different reviewer's own workbook; agreement would otherwise be counted as perfect.")
    ca, cb = str(first.get(COPY_ID) or ""), str(second.get(COPY_ID) or "")
    if ca and ca == cb:
        return (f"Both workbooks are the same reviewer copy ({ca}). Each reviewer must label their own copy, "
                "exported for them by name.")
    ra, rb = str(first.get(REVIEWER) or "").strip(), str(second.get(REVIEWER) or "").strip()
    if ra and rb and ra.casefold() == rb.casefold():
        return f"Both workbooks belong to the same reviewer ({ra})."
    return ""


class KeyMismatchError(ValueError):
    """The key file cannot be proven to belong to the reviewer workbook: no label may be translated."""


MAPPING_DIGEST = "Mapping digest"
DESIGN_DIGEST = "Design digest"


def _sha(obj) -> str:
    import hashlib
    import json
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:24].upper()


def mapping_digest(design_id, fingerprint, unit, rows, copies=None) -> str:
    """SHA-256 over the design identity and the review-code mapping (code shown -> internal review ID, report code
    -> report). Written to BOTH the reviewer workbook (About) and the key file. Order-independent.
    Threat model: detects an accidental mismatch (key of another project, cohort or design; edited or truncated
    mapping). It is an unkeyed digest, so it does NOT protect against someone who deliberately edits both files."""
    # 1.8.8: the row check code is part of the mapping when present (keys made before 1.8.8 still hash as before,
    # so they are recognised and then refused for lacking row integrity, not mistaken for an edited key)
    m = sorted([str(r.get("Review ID shown") or ""), str(r.get("Review ID") or ""), str(r.get("Report ID shown") or ""),
                str(r.get("Report") or "")] + ([norm_token(r.get(ROW_CHECK))] if norm_token(r.get(ROW_CHECK)) else [])
               for r in rows)
    payload = {"design": str(design_id), "fingerprint": str(fingerprint), "unit": str(unit), "mapping": m}
    if copies:          # 1.8.8 F2: every reviewer copy (its ID, reviewer and row check codes) is part of the mapping
        payload["copies"] = sorted([str(c.get(COPY_ID) or ""), str(c.get(REVIEWER) or ""),
                                    norm_id(c.get("Review ID shown") or ""), norm_token(c.get(ROW_CHECK))]
                                   for c in copies)
    return _sha(payload)


def design_digest(design) -> str:
    """SHA-256 over the immutable part of a sampling design (identity, unit, policy, cohort, strata counts and the
    sampled units), set by sampling_design(); a design object changed afterwards no longer matches."""
    strata = [[str(r.get("Stratum (Accio class)")), int(r.get("Eligible") or 0), int(r.get("Requested") or 0),
               int(r.get("Sampled") or 0)] for r in design.get("strata", [])]
    return _sha({"id": design.get("Design ID"), "unit": design.get("Unit"), "policy": design.get("Policy"),
                 "fingerprint": design.get("Cohort fingerprint"), "strata": strata,
                 "sampled": list(design.get("sampled", []))})


def shown_example(x) -> str:
    """An ID quoted in an error message: a review code (RV-0001) is shown; anything else (it could be an MRN
    typed into the workbook) is not repeated (1.10: no patient identifiers in messages)."""
    t = str(x or "").strip()
    return t if re.fullmatch(r"RV-\d{1,6}", t, re.I) else "(not shown)"


def review_codes(design):
    """{normalised code shown to the reviewer: internal review ID} for the units the reviewer labels."""
    out = {}
    for row in design.get("crosswalk_rows", []):
        shown, internal, rep = row.get("Review ID shown"), row.get("Review ID"), row.get("Report ID shown")
        if shown and internal and (not rep or rep == shown):
            out[norm_id(shown)] = str(internal)
    return out


def translate_verified(labels, design, workbook):
    """Labels keyed by the codes of a reviewer workbook -> internal review IDs, ONLY when the key file is proven
    to belong to that workbook. workbook: {"Design ID", "Mapping digest", "ids": every ID in the workbook's ID
    column, labelled or not}. Raises KeyMismatchError (nothing translated) when:
    the key has no mapping provenance or was edited (recomputed digest differs); the workbook and key carry
    different Design IDs or mapping digests; the workbook has duplicate, unknown or missing review IDs; or a
    label is for a code that is not in the mapping. Legacy (1.8.4 and older) MRN-based pairs - neither file has
    a mapping digest and the key has no codes - are returned unchanged (there is nothing to translate)."""
    wb_digest = str(workbook.get(MAPPING_DIGEST) or "")
    key_digest = str(design.get(MAPPING_DIGEST) or "")
    rows = design.get("crosswalk_rows", [])
    codes_in_key = any(r.get("Review ID shown") != r.get("Review ID") for r in rows)
    if not wb_digest and not key_digest:
        if codes_in_key:
            raise KeyMismatchError("The key file maps review codes but carries no mapping provenance (made by a "
                                   "1.8.5 release candidate). Draw and export a new review sample.")
        return dict(labels)                                    # legacy MRN-based workbook: IDs are the IDs
    if not wb_digest:
        raise KeyMismatchError("The reviewer workbook has no mapping digest on its About sheet, but the key file "
                               "has one: they were not exported together.")
    if not key_digest or not rows:
        raise KeyMismatchError("The key file has no mapping provenance (Mapping digest / Crosswalk): it is not the "
                               "key of this reviewer workbook, or it was made by an older version.")
    if mapping_digest(design.get("Design ID"), design.get("Cohort fingerprint"), design.get("Unit"), rows,
                      design.get("copies_rows")) != key_digest:
        raise KeyMismatchError("The key file's crosswalk or design identity was changed after export (its mapping "
                               "digest no longer matches its contents). Use the original key file.")
    if str(workbook.get("Design ID") or "") != str(design.get("Design ID") or ""):
        raise KeyMismatchError(f"The reviewer workbook belongs to design {workbook.get('Design ID') or '(none)'} "
                               f"but the key file to design {design.get('Design ID')}. Choose the key file that was "
                               "saved with this workbook.")
    if wb_digest != key_digest:
        raise KeyMismatchError("The reviewer workbook and the key file carry different mapping digests: the key "
                               "does not belong to this workbook (or one of them was edited).")
    codes = review_codes(design)
    _check_row_integrity(design, workbook, codes)
    ids = [norm_id(x) for x in workbook.get("ids", []) if str(x or "").strip()]
    dup = sorted({x for x in ids if ids.count(x) > 1})
    if dup:
        raise KeyMismatchError(f"The workbook lists {len(dup)} review ID(s) more than once (e.g. {shown_example(dup[0])}). "
                               "Review IDs must not be copied or edited.")
    unknown = sorted(set(ids) - set(codes))
    if unknown:
        raise KeyMismatchError(f"The workbook has {len(unknown)} review ID(s) that are not in the key file "
                               f"(e.g. {shown_example(unknown[0])}). Review IDs must not be edited.")
    missing = set(codes) - set(ids)
    if missing:
        raise KeyMismatchError(f"{len(missing)} review ID(s) of the key file are missing from the workbook's ID "
                               "column (rows deleted, or the wrong sheet/column was chosen).")
    stray = [k for k in labels if norm_id(k) not in codes]
    if stray:
        raise KeyMismatchError(f"{len(stray)} label(s) are for IDs that are not review codes of this workbook.")
    return {codes[norm_id(k)]: v for k, v in labels.items()}


ROW_REFUSAL = ("Review ID and row check code do not match{detail}. The workbook may have been partially sorted "
               "(a single column moved) or modified. No labels were imported. Restore the reviewer's original "
               "workbook, or re-export the review package.")


def _check_row_integrity(design, workbook, codes):
    """1.8.8 row integrity: every row of the label sheet must carry the (Review ID, row check) pair the key file
    recorded for it, each exactly once, so that the label and notes read from that row belong to that unit.
    Keys with a mapping digest but no row checks (1.8.6 / 1.8.7) are refused: re-export (no weaker fallback)."""
    if not design.get("copies") or str(design.get(ROW_INTEGRITY) or "") != ROW_INTEGRITY_VERSION:
        raise KeyMismatchError("This review package was made before Accio 1.8.8 and has no row-integrity check, so it "
                               "cannot be proven that each label is still on its own patient's row. No labels were "
                               "imported. Export a new review package with this version and have it reviewed again.")
    copy_id = str(workbook.get(COPY_ID) or "")
    if not copy_id:
        raise KeyMismatchError(ROW_REFUSAL.format(detail=" (the workbook's About sheet has no reviewer copy ID)"))
    if copy_id not in design["copies"]:
        raise KeyMismatchError("This reviewer workbook is not one of the reviewer copies recorded in the key file "
                               f"(copy {copy_id}). No labels were imported. Use the key file saved with it.")
    if str(workbook.get(REVIEWER) or "") != str(design["copies"][copy_id].get(REVIEWER) or ""):
        raise KeyMismatchError("The reviewer named on the workbook's About sheet was changed after export. No labels "
                               "were imported. Use the reviewer's original workbook.")
    tokens = review_tokens(design, copy_id)
    if set(tokens) != set(codes):
        raise KeyMismatchError("The key file does not hold a row check code for every review unit; use the original "
                               "key file.")
    if str(workbook.get(ROW_INTEGRITY) or "") != ROW_INTEGRITY_VERSION:
        raise KeyMismatchError(ROW_REFUSAL.format(detail=" (the workbook's About sheet has no row-integrity version)"))
    rows = workbook.get("rows")
    if rows is None or any(t is None for _a, t in rows):
        raise KeyMismatchError(ROW_REFUSAL.format(detail=" (the 'Row check' column is missing)"))
    if [norm_id(a) for a, _ in rows] != [norm_id(x) for x in workbook.get("ids", []) if str(x or "").strip()]:
        raise KeyMismatchError(ROW_REFUSAL.format(detail=" (the IDs given do not come from the checked rows)"))
    seen_t, bad = set(), 0
    for a, t in rows:
        t = norm_token(t)
        if not t:
            raise KeyMismatchError(ROW_REFUSAL.format(detail=f" (row of {a} has no row check code)"))
        if t in seen_t:
            raise KeyMismatchError(ROW_REFUSAL.format(detail=" (a row check code appears on more than one row)"))
        seen_t.add(t)
        if tokens.get(norm_id(a)) != t:
            bad += 1
    if bad:
        raise KeyMismatchError(ROW_REFUSAL.format(detail=f" on {bad} row(s)"))
    internal = [codes[norm_id(a)] for a, _ in rows if norm_id(a) in codes]
    if len(internal) != len(set(internal)):
        raise KeyMismatchError("Two review rows lead to the same patient in the key file; the key is not usable.")


def translate_states(states, design, workbook):
    """collect_label_states() output with every state (positive, negative, indeterminate, conflicting,
    unrecognised) translated through the SAME verified mapping as translate_verified. Raises KeyMismatchError
    (nothing translated) under the same conditions; an ID in any state must be a review code of the workbook."""
    every = {**{k: True for k in states["indeterminate"] | states["conflicting"] | states["unrecognised"]},
             **states["labels"]}
    translate_verified(every, design, workbook)                   # all checks; raises on any problem
    codes = review_codes(design)                                  # empty for a legacy MRN key: IDs unchanged

    def tr(k):
        return codes[norm_id(k)] if codes else k
    return {"labels": {tr(k): v for k, v in states["labels"].items()},
            "indeterminate": {tr(k) for k in states["indeterminate"]},
            "conflicting": {tr(k) for k in states["conflicting"]},
            "unrecognised": {tr(k) for k in states["unrecognised"]}, "repeated": states["repeated"]}


def translate_labels(labels, design, workbook=None):
    """DEPRECATED compatibility entry point; there is ONE identity translation, translate_verified.
    With the workbook's provenance (Design ID, mapping digest, every ID in its ID column) it simply calls
    translate_verified. Without it, it is only allowed for a key that maps nothing (legacy MRN-based keys and
    non-pseudonymous exports, whose review IDs ARE the internal IDs): any key with review codes raises
    KeyMismatchError, so a coded workbook can never be translated without verification, and there is no
    fallback to MRN or other identifiers."""
    import warnings
    warnings.warn("translate_labels is deprecated; use translate_verified(labels, key_design, workbook)",
                  DeprecationWarning, stacklevel=2)
    if workbook is not None:
        return translate_verified(labels, design, workbook)
    rows = design.get("crosswalk_rows") or []
    if any(r.get("Review ID shown") != r.get("Review ID") for r in rows) or any(
            norm_id(k) != norm_id(v) for k, v in (design.get("crosswalk") or {}).items()):
        raise KeyMismatchError("This key maps review codes: labels can only be translated together with the "
                               "reviewer workbook's provenance (translate_verified). Nothing was translated.")
    return dict(labels)


def strata_rows(eligible_counts, sampled_counts, requested=None):
    """The design's stratum table (as sampling_design writes it) from eligible and sampled counts."""
    return [{"Stratum (Accio class)": c, "Eligible": eligible_counts.get(c, 0),
             "Requested": (requested or {}).get(c, 0), "Sampled": sampled_counts.get(c, 0),
             "Inclusion probability": (sampled_counts.get(c, 0) / eligible_counts[c]) if eligible_counts.get(c) else None,
             "Sampling weight": (eligible_counts[c] / sampled_counts[c]) if sampled_counts.get(c) else None}
            for c in RANK]


def provenance(design, results, policy, labels, labels_design_id="", states=None):
    """Everything validate() needs to decide on weighting, from a key file's design (read_design).
    states (collect_label_states, translated): splits 'without a label' into indeterminate / invalid / missing."""
    ok, reasons, info = verify_design(design, results, policy, labels, labels_design_id, states)
    return {"verified": ok, "reasons": reasons, "info": info, "Design ID": design.get("Design ID"),
            "unit": design.get("Unit"), "strata": design.get("strata", [])}


def verify_design(design, results, policy, labels, labels_design_id="", states=None):
    """Check that labels come from THIS review sample of THIS cohort. Returns (verified, reasons, info)."""
    reasons = []
    unit = design.get("Unit", "")
    if labels_design_id and labels_design_id != design.get("Design ID"):
        reasons.append(f"labels file belongs to design {labels_design_id}, key file to {design.get('Design ID')}")
    if not labels_design_id:
        reasons.append("the labels file carries no Design ID (not an Accio review sheet)")
    if design.get("Policy") != policy:
        reasons.append(f"sample drawn under policy {design.get('Policy')}, current analysis uses {policy}")
    if unit not in ("patient", "report") or design.get("Cohort fingerprint") != cohort_fingerprint(results, unit, policy):
        reasons.append("the current results are not the cohort the sample was drawn from (fingerprint differs)")
    if unit in ("patient", "report") and design.get("strata"):
        rec = {str(r["Stratum (Accio class)"]): int(r["Eligible"] or 0) for r in design["strata"]}
        now = cohort_counts(results, unit, policy)
        if any(rec.get(c, 0) != now[c] for c in RANK):
            reasons.append(f"recorded eligible {unit} counts {rec} differ from the current counts {now}")
    elif unit in ("patient", "report"):
        reasons.append("the key file has no strata table")
    sampled = {norm_id(x) for x in design.get("sampled", [])}
    lab = {norm_id(k) for k in labels}
    info = {"Sampled cases": len(sampled), "Labelled sampled cases": len(sampled & lab),
            "Sampled cases without a label": len(sampled - lab), "Labels not in the sample": len(lab - sampled)}
    if states is not None:                     # why a sampled unit has no positive/negative label
        ind = {norm_id(k) for k in states.get("indeterminate", ())}
        inv = {norm_id(k) for k in states.get("conflicting", ())} | {norm_id(k) for k in states.get("unrecognised", ())}
        no_pn = sampled - lab
        info["Sampled units labelled indeterminate"] = len(no_pn & ind)
        info["Sampled units with an invalid answer"] = len((no_pn & inv) - ind)
        info["Sampled units with no answer (missing)"] = len(no_pn - ind - inv)
    if lab - sampled:
        reasons.append(f"{len(lab - sampled)} labels are for cases that were not sampled")
    return not reasons, reasons, info


def validate(results, labels, key, policy=DEFAULT_POLICY, design="Unknown", provenance=None,
             weighting=DESIGN_WEIGHTED, states=None):
    """Validation at two operating points plus a score-cut-off table and error list. Cohort-weighted
    estimates are computed only when design is DESIGN_ACCIO AND provenance (from verify_design) is verified;
    a declared but unverified design gives unweighted results only."""
    matched = match_labels(results, labels, key, policy)
    strict = metrics([(r.classification == "Likely", t) for r, t in matched])
    lenient = metrics([(r.classification != "Unlikely", t) for r, t in matched])
    cuts = sorted({0.0} | {float(r.score) for r, _ in matched})
    curve = []
    for c in cuts:
        m = metrics([(r.score >= c and r.score > 0, t) for r, t in matched])
        curve.append({"Score ≥": c, "Sensitivity": m["Sensitivity"][0], "Specificity": m["Specificity"][0],
                      "PPV": m["PPV"][0], "TP": m["TP"], "FP": m["FP"], "FN": m["FN"], "TN": m["TN"]})
    # disagreement at either operating point (Likely-only or Likely+Possible)
    errors = [(r, t) for r, t in matched
              if (r.classification == "Likely") != t or (r.classification != "Unlikely") != t]
    out = {"matched": len(matched), "labels": len(labels), "strict": strict, "lenient": lenient,
           "curve": curve, "errors": errors, "key": key}
    out["design"], out["policy"] = design, policy
    prov = provenance or {}
    out["provenance"] = prov
    out["weighted"] = False
    try:
        unit = sampling_unit(prov.get("unit") or key)
    except ValueError:
        unit = None
    elig = eligible(results, policy)
    out["eligible reports"] = len(elig)
    out["eligible patient units"] = len({patient_key(r) for r in elig})
    if design == DESIGN_ACCIO and prov.get("verified") and unit:
        if prov.get("unit") and key in ("MRN", "Accession") and UNIT_OF_KEY[key] != prov["unit"]:
            out["weighted_note"] = (f"Not weighted: labels matched by {key} ({UNIT_OF_KEY[key]} level) but the "
                                    f"sample was drawn by {prov['unit']}.")
        else:
            ind = None
            if states is not None:             # sampled units the reviewer called indeterminate, by stratum
                ind = match_labels(results, {k: True for k in states.get("indeterminate", ())}, key, policy)
            out.update(sampling_weighted(results, matched, unit, prov.get("strata"), policy=policy,
                                         method=weighting, indeterminate=ind))
            out["weighted"] = "strict_w" in out
        out["design"] = design + f" — verified (design {prov.get('Design ID', '')})"
    elif design == DESIGN_ACCIO and prov.get("verified"):
        out["design"] = design + " — verified, but the sampling unit is unknown"
        out["weighted_note"] = "Not weighted: the sampling unit was not recorded with the design."
    elif design == DESIGN_ACCIO:
        out["design"] = design + " — declared, NOT verified"
        out["weighted_note"] = ("The sample could not be verified as Accio's review sample of this cohort ("
                                + "; ".join(prov.get("reasons", ["no key file checked"]))
                                + "). Unweighted results only; they describe the labelled cases.")
    else:
        out["weighted_note"] = (f"Sampling design: {design}. Inclusion probabilities are not known, so no "
                                "cohort-weighted estimate is given; the figures describe the labelled cases only.")
    unit_text = {"patient": "patients (stratum = class of the highest-ranked eligible report; reference = the "
                            "expert's patient-level label; a report without MRN is its own patient)",
                 "report": "reports"}
    out["unit"] = unit_text.get(unit, "review units (unit not recorded)")
    out["warnings"] = small_n_warnings(strict, "Likely-only") + small_n_warnings(lenient, "Likely+Possible")
    if len(matched) < len(labels):
        out["warnings"].append(f"{len(labels) - len(matched)} labels did not match any eligible {key} "
                               "(unmatched labels).")
    pinfo = prov.get("info", {})
    if pinfo.get("Sampled cases without a label"):
        if "Sampled units labelled indeterminate" in pinfo:
            out["warnings"].append(
                f"{pinfo['Sampled cases without a label']} sampled units have no positive/negative label: "
                f"{pinfo['Sampled units labelled indeterminate']} indeterminate, "
                f"{pinfo['Sampled units with no answer (missing)']} missing (no answer), "
                f"{pinfo['Sampled units with an invalid answer']} invalid (unmatched sampled cases). None of them is "
                "counted as negative.")
        else:
            out["warnings"].append(f"{pinfo['Sampled cases without a label']} sampled cases have no positive/"
                                   "negative label (unmatched sampled cases: missing, indeterminate or invalid; "
                                   "not counted as negative).")
    out["unmatched labels"] = len(labels) - len(matched)
    if states is not None:
        n_pos = sum(1 for v in labels.values() if v)
        out["label counts"] = {
            "Positive": n_pos, "Negative": len(labels) - n_pos,
            "Indeterminate": len(states.get("indeterminate", ())),
            "Invalid (conflicting or unrecognised)": len(states.get("conflicting", ())) + len(states.get("unrecognised", ())),
            "Missing (sampled, no answer)": pinfo.get("Sampled units with no answer (missing)", "not known (no design)")}
        out["label counts note"] = ("Positive and negative labels enter the estimates. Indeterminate, invalid and "
                                    "missing answers are reported here and never counted as negative; when any "
                                    "sampled unit lacks a positive/negative label, design-weighted estimates are "
                                    "withheld.")
    return out


# --------------------------------------------------------------------------- #
# Correction for the stratified review sample
# --------------------------------------------------------------------------- #
UNIT_OF_KEY = {"MRN": "patient", "Accession": "report", "patient": "patient", "report": "report"}


def sampling_unit(key_or_unit):
    """'patient' or 'report'. The Review ID column can hold either, so it is NOT accepted here: the unit must
    come from the verified sampling design."""
    if key_or_unit not in UNIT_OF_KEY:
        raise ValueError(f"the sampling unit cannot be inferred from {key_or_unit!r}; pass 'patient' or 'report'")
    return UNIT_OF_KEY[key_or_unit]


def cohort_counts(results, unit, policy=DEFAULT_POLICY):
    """Eligible sampling units per Accio class (the sampling frame's strata).
    unit 'patient' (or key 'MRN'): each patient once (patient_key: normalised MRN; a report without MRN is its
    own patient), in the stratum of the highest-ranked eligible report — the same frame review_sample and
    sampling_design use. unit 'report' (or key 'Accession'): each eligible report once, by its own class."""
    unit = sampling_unit(unit)
    results = eligible(results, policy)
    if unit == "patient":
        by = defaultdict(list)
        for r in results:
            by[patient_key(r)].append(r)
        classes = [representative(rs, HIGHEST).classification for rs in by.values()]
    else:
        classes = [r.classification for r in results]
    n = {c: 0 for c in RANK}
    for c in classes:
        n[c] += 1
    return n


def _weighted_table(rows, positive):
    """rows: (class, truth, weight). Weighted TP/FP/FN/TN and the derived proportions."""
    tp = fp = fn = tn = 0.0
    for cls, t, w in rows:
        p = positive(cls)
        if p and t:
            tp += w
        elif p:
            fp += w
        elif t:
            fn += w
        else:
            tn += w
    n = tp + fp + fn + tn
    div = lambda a, b: a / b if b else float("nan")
    out = {"TP": tp, "FP": fp, "FN": fn, "TN": tn, "N": n, "Sensitivity": div(tp, tp + fn),
           "Specificity": div(tn, tn + fp), "PPV": div(tp, tp + fp), "NPV": div(tn, tn + fn),
           "Accuracy": div(tp + tn, n)}
    pr, se = out["PPV"], out["Sensitivity"]
    out["F1"] = 2 * pr * se / (pr + se) if pr == pr and se == se and pr + se else float("nan")
    if n:
        po = (tp + tn) / n
        pe = ((tp + fp) * (tp + fn) + (fn + tn) * (fp + tn)) / (n * n)
        out["Kappa"] = (po - pe) / (1 - pe) if pe != 1 else float("nan")
    else:
        out["Kappa"] = float("nan")
    return out




def sampling_weighted(results, matched, unit, strata=None, reps=1000, seed=2026, policy=DEFAULT_POLICY,
                      method=DESIGN_WEIGHTED, indeterminate=None):
    """Cohort estimates from a sample stratified by Accio class, in the unit that was SAMPLED.

    unit: 'patient' or 'report' (from the verified design; never guessed from the label column).
    strata: the design's recorded rows (Stratum, Eligible, Sampled ...). Required: the recorded eligible counts
    must equal the counts recalculated now, and the recorded sampled counts give the inclusion probabilities.

    DESIGN_WEIGHTED (default): weight = N_c / sampled_c. Only when every sampled unit is labelled; otherwise no
    estimate is returned (a missing label is never treated as negative, and the labelled cases alone would
    not have the recorded inclusion probabilities).
    NONRESPONSE_ADJUSTED (explicit choice): weight = N_c / labelled_c, which assumes that, within each stratum,
    whether a case was labelled does not depend on its true status. Bounds are given by setting every missing
    label to negative, then to positive, at the design weight N_c / sampled_c.
    95 % CIs: stratified bootstrap within each class (fixed seed)."""
    try:
        unit = sampling_unit(unit)
    except ValueError as e:
        return {"weighted_note": f"Not weighted: {e}."}
    N = cohort_counts(results, unit, policy)
    by = {c: [t for r, t in matched if r.classification == c] for c in RANK}
    labelled = {c: len(by[c]) for c in RANK}
    info = {"weight unit": unit, "cohort": N, "labelled": labelled}
    if not strata:
        info["weighted_note"] = "Not weighted: the design's recorded strata were not supplied."
        return info
    rec = {str(r["Stratum (Accio class)"]): r for r in strata}
    rec_el = {c: int(rec[c]["Eligible"]) if c in rec else 0 for c in RANK}
    sampled = {c: int(rec[c]["Sampled"]) if c in rec else 0 for c in RANK}
    missing = {c: sampled[c] - labelled[c] for c in RANK}
    info.update(sampled=sampled, missing=missing, recorded_eligible=rec_el)
    if rec_el != N:
        info["weighted_note"] = (f"Not weighted: the recorded eligible {unit} counts {rec_el} differ from the "
                                 f"counts recalculated now {N}.")
        return info
    if any(v < 0 for v in missing.values()):
        info["weighted_note"] = "Not weighted: more labelled units than sampled units in a stratum."
        return info
    ind = {c: 0 for c in RANK}
    for r, _t in (indeterminate or []):
        ind[r.classification] += 1
    info["indeterminate"] = ind
    absent = [c for c in RANK if N[c] and not by[c]]
    if absent:
        info["weighted_note"] = "Not weighted: no labelled " + " / ".join(
            c + (f" cases ({ind[c]} sampled {c} {unit}s were labelled indeterminate)" if ind[c] else " cases")
            for c in absent) + "."
        return info
    if any(missing.values()) and method == DESIGN_WEIGHTED:
        def why(c):
            if indeterminate is None:
                return f"{missing[c]} of {sampled[c]} sampled {c}"
            return (f"{missing[c]} of {sampled[c]} sampled {c} ({min(ind[c], missing[c])} indeterminate, "
                    f"{max(missing[c] - ind[c], 0)} missing or invalid)")
        info["weighted_note"] = ("Not weighted: " + ", ".join(why(c) for c in RANK if missing[c])
                                 + f" {unit}s have no label (no positive/negative answer). Design weights need every sampled "
                                 "unit labelled 1 or 0 (indeterminate is not negative and cannot be filled in); "
                                 "results below are unweighted and describe the labelled cases only.")
        return info
    if method == DESIGN_WEIGHTED:
        w = {c: N[c] / sampled[c] if sampled[c] else 0.0 for c in RANK}
        info["assumption"] = "Every sampled unit labelled; weights are the inverse inclusion probabilities."
    else:
        w = {c: N[c] / labelled[c] if labelled[c] else 0.0 for c in RANK}
        info["assumption"] = ("Labelled units re-weighted within each stratum: assumes that, within a stratum, "
                              "having a label does not depend on the true status (missing at random).")
    info["weights"], info["method"] = w, method
    ops = {"strict": lambda c: c == "Likely", "lenient": lambda c: c != "Unlikely"}
    rng = random.Random(seed)
    boots = {o: [] for o in ops}
    status = {}
    for _ in range(reps):
        rows = []
        for c in RANK:
            if by[c]:
                rows += [(c, rng.choice(by[c]), w[c]) for _ in by[c]]
        for o, f in ops.items():
            boots[o].append(_weighted_table(rows, f))
    for o, f in ops.items():
        est = _weighted_table([(c, t, w[c]) for c in RANK for t in by[c]], f)
        for k in ("Sensitivity", "Specificity", "PPV", "NPV", "Accuracy"):
            vals = sorted(b[k] for b in boots[o] if b[k] == b[k])
            lo = vals[int(0.025 * (len(vals) - 1))] if vals else float("nan")
            hi = vals[int(0.975 * (len(vals) - 1))] if vals else float("nan")
            est[k] = (est[k], lo, hi)
            status.setdefault(o, {})[k] = weighted_interval_status(vals, reps)
        info[o + "_w"] = est
        info[o + "_w_status"] = status[o]
    if method == NONRESPONSE_ADJUSTED and any(missing.values()):
        dw = {c: N[c] / sampled[c] for c in RANK if sampled[c]}
        for name, fill in (("missing all negative", False), ("missing all positive", True)):
            rows = [(c, t, dw[c]) for c in RANK for t in by[c]] + [(c, fill, dw[c]) for c in RANK
                                                                   for _ in range(missing[c])]
            info["bounds " + name] = {o: _weighted_table(rows, f) for o, f in ops.items()}
    return info


# --------------------------------------------------------------------------- #
# Review sample
# --------------------------------------------------------------------------- #
def review_sample(results, per_class=None, seed=2026, unit="patient", policy=DEFAULT_POLICY):
    """Stratified random sample for manual review (default 50 Likely, 50 Possible, 100 Unlikely).

    unit "patient" (default): each patient is one sampling unit, represented by their highest-ranked report
    and stratified by that report's class, which is the same unit and stratum validate() uses when labels are
    matched by MRN. (Before 1.8 reports were sampled, so a patient could be drawn twice or drawn under a class
    that was not their patient-level class, and the sampling weights did not fit.) A report without an MRN
    counts as its own patient. unit "report": every report is a unit; use it with accession-level labels."""
    per_class = per_class or {"Likely": 50, "Possible": 50, "Unlikely": 100}
    rng = random.Random(seed)
    results = eligible(results, policy)
    if unit == "patient":
        by = defaultdict(list)
        for r in results:
            by[patient_key(r)].append(r)
        units = [representative(rs, HIGHEST) for rs in by.values()]
    elif unit == "report":
        units = list(results)
    else:
        raise ValueError(f"unknown sampling unit: {unit}")
    out = []
    for cls, n in per_class.items():
        pool = [r for r in units if r.classification == cls]
        out += rng.sample(pool, min(n, len(pool)))
    rng.shuffle(out)          # blind the reviewer to Accio's class order
    return out


SMALL_N = 30


def small_n_warnings(m, label):
    """Plain warnings when a proportion rests on too few cases to be read on its own."""
    out = []
    for name, num, den in (("Sensitivity", "TP", ("TP", "FN")), ("Specificity", "TN", ("TN", "FP")),
                           ("PPV", "TP", ("TP", "FP")), ("NPV", "TN", ("TN", "FN"))):
        d = sum(m[k] for k in den)
        if d < SMALL_N:
            out.append(f"{label} {name} is based on {d:g} cases (fewer than {SMALL_N}); read it with its "
                       "confidence interval.")
    return out


# --------------------------------------------------------------------------- #
# Inter-rater agreement
# --------------------------------------------------------------------------- #
def kappa(a, b):
    """Cohen's kappa between two lists of booleans."""
    n = len(a)
    if not n:
        return float("nan")
    po = sum(x == y for x, y in zip(a, b)) / n
    pa, pb = sum(a) / n, sum(b) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return (po - pe) / (1 - pe) if pe != 1 else float("nan")


def inter_rater(results, labels1, labels2, key, policy=DEFAULT_POLICY):
    """Reviewer 1 vs reviewer 2, and Accio vs each, on the reports both reviewers labelled."""
    labels1 = {norm_id(k): v for k, v in labels1.items()}
    labels2 = {norm_id(k): v for k, v in labels2.items()}
    common = [k for k in labels1 if k in labels2]
    # same rule as validate(): one row per patient (best report) or per accession
    by_key = {(patient_key(r) if key == "MRN" else norm_id(r.meta.get(key))): r
              for r, _t in match_labels(results, {k: True for k in common}, key, policy)}
    common_r = [k for k in common if k in by_key]
    r1 = [labels1[k] for k in common_r]
    r2 = [labels2[k] for k in common_r]
    acc_strict = [by_key[k].classification == "Likely" for k in common_r]
    acc_len = [by_key[k].classification != "Unlikely" for k in common_r]
    return {
        "n": len(common_r),
        "Reviewer 1 vs Reviewer 2": kappa(r1, r2),
        "Accio (Likely) vs Reviewer 1": kappa(acc_strict, r1),
        "Accio (Likely) vs Reviewer 2": kappa(acc_strict, r2),
        "Accio (Likely+Possible) vs Reviewer 1": kappa(acc_len, r1),
        "Accio (Likely+Possible) vs Reviewer 2": kappa(acc_len, r2),
        "Raw agreement R1–R2": (sum(x == y for x, y in zip(r1, r2)) / len(r1)) if r1 else float("nan"),
        "disagreements": [k for k in common_r if labels1[k] != labels2[k]],
    }


STATES = ("Positive", "Negative", "Indeterminate", "Missing", "Invalid")


def _state(states, k):
    if k in states["labels"]:
        return "Positive" if states["labels"][k] else "Negative"
    if k in states["indeterminate"]:
        return "Indeterminate"
    if k in states["conflicting"] or k in states["unrecognised"]:
        return "Invalid"
    return "Missing"


def _kappa_cat(pairs, cats):
    """Unweighted Cohen's kappa for categorical pairs; NaN when undefined (no pairs, or expected agreement 1)."""
    n = len(pairs)
    if not n:
        return float("nan")
    po = sum(a == b for a, b in pairs) / n
    pe = sum((sum(a == c for a, _ in pairs) / n) * (sum(b == c for _, b in pairs) / n) for c in cats)
    return (po - pe) / (1 - pe) if pe < 1 else float("nan")


def kappa_interval_status(pairs, cats, est, reps=1000, seed=2026) -> str:
    """1.8.8 F4 (reporting only; the estimator is unchanged): "" when the bootstrap interval of kappa describes
    the uncertainty, else "Not estimable: <reason>". Distinguishes too little information, an undefined kappa,
    and a degenerate bootstrap (every resample identical, so a zero-width interval)."""
    if len(pairs) < 2:
        return "Not estimable: fewer than 2 units rated by both reviewers"
    if est != est:
        return "Not estimable: kappa is undefined (all answers fall in one category, so chance agreement is 1)"
    rng = random.Random(seed)
    vals = [v for v in (_kappa_cat([rng.choice(pairs) for _ in pairs], cats) for _ in range(reps)) if v == v]
    if len(vals) < reps * 0.9:
        return ("Not estimable: kappa is undefined in more than 10 % of bootstrap resamples (one category "
                "dominates; too little information)")
    if min(vals) == max(vals):
        return (f"Not estimable: degenerate bootstrap - every resample gave {vals[0]:.3f} (for example complete agreement, or one "
                "reviewer always giving the same answer); a zero-width interval does not express the uncertainty")
    return ""


def weighted_interval_status(vals, reps) -> str:
    """Same safeguard for a stratified-bootstrap interval of a weighted proportion (vals = the defined
    resample values). A non-zero-width interval touching 0 % or 100 % is a legitimate boundary result."""
    if not vals:
        return "Not estimable: undefined in every resample (no labelled units in the denominator)"
    if len(vals) < reps * 0.9:
        return "Not estimable: undefined in more than 10 % of resamples (too few labelled units in the denominator)"
    if min(vals) == max(vals):
        return (f"Not estimable: degenerate bootstrap - every resample gave {vals[0]:.1%} (every labelled unit in "
                "the denominator has the same result); a zero-width interval does not express the uncertainty")
    return ""


def _boot_ci(pairs, cats, reps=1000, seed=2026):
    if len(pairs) < 2:
        return (float("nan"), float("nan"))
    rng = random.Random(seed)
    vals = sorted(v for v in (_kappa_cat([rng.choice(pairs) for _ in pairs], cats) for _ in range(reps)) if v == v)
    if len(vals) < reps * 0.9:                  # kappa undefined in many resamples: no honest interval
        return (float("nan"), float("nan"))
    return vals[int(0.025 * (len(vals) - 1))], vals[int(0.975 * (len(vals) - 1))]


def rater_agreement(states1, states2, units):
    """Agreement of two reviewers over a FIXED list of review units (the design's sampled units, or for a
    legacy workbook the IDs in the workbooks), matched only by internal review ID - never by row, order or
    file name. Each unit has one state per reviewer: Positive, Negative, Indeterminate, Missing (no answer)
    or Invalid (conflicting / unrecognised answer). Missing is never negative; indeterminate is never dropped.

    Returns the full state-by-state table, the counts asked for by the protocol, and:
      3-category agreement (Positive / Negative / Indeterminate; units where both gave one of these):
        raw agreement with Wilson 95 % CI, unweighted Cohen's kappa with bootstrap 95 % CI;
      binary agreement (units where BOTH said positive or negative; indeterminate excluded, denominator shown):
        raw agreement (Wilson CI), Cohen's kappa (bootstrap CI), positive agreement 2a/(2a+b+c), negative
        agreement 2d/(2d+b+c), prevalence index |a-d|/n and bias index |b-c|/n, with a note when they make
        kappa hard to interpret. Undefined values are NaN with the reason, never 0."""
    raw = [norm_id(u) for u in units]
    if len(raw) != len(set(raw)):
        raise ValueError("duplicate review units")
    units = raw

    def norm_states(st):
        return {"labels": {norm_id(k): v for k, v in st["labels"].items()},
                **{f: {norm_id(k) for k in st[f]} for f in ("indeterminate", "conflicting", "unrecognised")}}
    states1, states2 = norm_states(states1), norm_states(states2)
    s1 = {k: _state(states1, k) for k in units}
    s2 = {k: _state(states2, k) for k in units}
    table = {a: {b: sum(1 for k in units if s1[k] == a and s2[k] == b) for b in STATES} for a in STATES}
    known1 = set(states1["labels"]) | states1["indeterminate"] | states1["conflicting"] | states1["unrecognised"]
    known2 = set(states2["labels"]) | states2["indeterminate"] | states2["conflicting"] | states2["unrecognised"]
    outside = sorted((known1 | known2) - set(units))
    cat3 = ("Positive", "Negative", "Indeterminate")
    p3 = [(s1[k], s2[k]) for k in units if s1[k] in cat3 and s2[k] in cat3]
    p2 = [(s1[k], s2[k]) for k in units if s1[k] in cat3[:2] and s2[k] in cat3[:2]]
    a = table["Positive"]["Positive"]
    d = table["Negative"]["Negative"]
    b = table["Positive"]["Negative"]
    c = table["Negative"]["Positive"]
    n2, n3 = len(p2), len(p3)
    agree3 = sum(x == y for x, y in p3)
    out = {
        "units": len(units), "table": table, "states": STATES,
        "Matched review units (both reviewers answered P/N/I)": n3,
        "Positive-positive": a, "Negative-negative": d,
        "Positive-negative disagreements": b + c,
        "Positive-indeterminate disagreements": table["Positive"]["Indeterminate"] + table["Indeterminate"]["Positive"],
        "Negative-indeterminate disagreements": table["Negative"]["Indeterminate"] + table["Indeterminate"]["Negative"],
        "Indeterminate-indeterminate": table["Indeterminate"]["Indeterminate"],
        "Missing labels (reviewer 1)": sum(v == "Missing" for v in s1.values()),
        "Missing labels (reviewer 2)": sum(v == "Missing" for v in s2.values()),
        "Invalid labels (reviewer 1)": sum(v == "Invalid" for v in s1.values()),
        "Invalid labels (reviewer 2)": sum(v == "Invalid" for v in s2.values()),
        "Unmatched review units (not answered by both)": len(units) - n3,
        "Labels for IDs outside the review units": len(outside),
        "3-category n": n3,
        "3-category raw agreement": (agree3 / n3, *wilson(agree3, n3)[1:]) if n3 else (float("nan"),) * 3,
        "3-category kappa": (_kappa_cat(p3, cat3), *_boot_ci(p3, cat3)),
        "binary n (both positive or negative)": n2,
        "binary raw agreement": ((a + d) / n2, *wilson(a + d, n2)[1:]) if n2 else (float("nan"),) * 3,
        "binary kappa": (_kappa_cat(p2, cat3[:2]), *_boot_ci(p2, cat3[:2])),
        "positive agreement": (2 * a / (2 * a + b + c)) if (2 * a + b + c) else float("nan"),
        "negative agreement": (2 * d / (2 * d + b + c)) if (2 * d + b + c) else float("nan"),
        "prevalence index": abs(a - d) / n2 if n2 else float("nan"),
        "bias index": abs(b - c) / n2 if n2 else float("nan"),
        "excluded from binary kappa": {"indeterminate (either reviewer)": n3 - n2,
                                       "missing or invalid (either reviewer)": len(units) - n3},
        "per_unit": [(k, s1[k], s2[k]) for k in units],
        "disagreements": [k for k in units if s1[k] != s2[k] or s1[k] in ("Missing", "Invalid")],
    }
    notes = []
    if not n3:
        notes.append("No review unit was answered by both reviewers: agreement cannot be calculated.")
    for name in ("3-category kappa", "binary kappa"):
        if out[name][0] != out[name][0] and (n3 if name.startswith("3") else n2):
            notes.append(f"{name} is undefined: both reviewers used a single category throughout (expected "
                         "agreement = 1); report raw agreement instead.")
    if n2 and out["prevalence index"] > 0.5:
        notes.append("Prevalence index > 0.5: one category dominates, so kappa can be low despite high raw "
                     "agreement (kappa paradox). Read positive and negative agreement as well.")
    if n2 and out["bias index"] > 0.2:
        notes.append("Bias index > 0.2: the reviewers' rates of positive answers differ markedly.")
    if n3 and n3 < 30:
        notes.append(f"Only {n3} units answered by both reviewers: confidence intervals are wide.")
    out["interval status"] = {"3-category kappa": kappa_interval_status(p3, cat3, out["3-category kappa"][0]),
                              "binary kappa": kappa_interval_status(p2, cat3[:2], out["binary kappa"][0])}
    out["notes"] = notes
    return out


# --------------------------------------------------------------------------- #
# Learned weights (L2-regularised logistic regression, pure Python)
# --------------------------------------------------------------------------- #
def _features(result, concept_names):
    """Best certainty-weighted strength of each concept in a report, in [0, 1.5]."""
    best = {}
    for h in result.hits:
        if h.negated or h.other_person:
            continue
        f = 0.5 if h.uncertain else 0.75 if h.probable else 1.0
        f *= 0.5 if h.section == "history" else 1.0
        best[h.concept] = max(best.get(h.concept, 0), f)
    return [best.get(c, 0.0) for c in concept_names]


def fit_logistic(X, y, l2=1.0, iters=3000, lr=0.3):
    n, d = len(X), len(X[0]) if X else 0
    w, b = [0.0] * d, 0.0
    for _ in range(iters):
        gw, gb = [0.0] * d, 0.0
        for xi, yi in zip(X, y):
            z = b + sum(wj * xj for wj, xj in zip(w, xi))
            p = 1 / (1 + math.exp(-max(-30, min(30, z))))
            e = p - yi
            gb += e
            for j in range(d):
                gw[j] += e * xi[j]
        b -= lr * gb / n
        for j in range(d):
            w[j] -= lr * (gw[j] / n + l2 * w[j] / n)
    return w, b


def _fit_points(X, y, profile):
    """Fit, scale to Accio points, and choose Likely (Youden) / Possible (90 % sensitivity) cut-offs."""
    w, _b = fit_logistic(X, y)
    old_max = max((abs(c.weight) for c in profile.concepts), default=1) or 1
    new_max = max((abs(x) for x in w), default=1) or 1
    pts = [round(x * old_max / new_max, 1) for x in w]
    scores = [sum(p * x for p, x in zip(pts, xi)) for xi in X]
    best, sens90 = None, None
    for c in sorted(set(scores)):
        m = metrics([(s >= c and s > 0, bool(t)) for s, t in zip(scores, y)])
        se, sp = m["Sensitivity"][0], m["Specificity"][0]
        if se == se and sp == sp:
            j = se + sp - 1
            if best is None or j > best[0]:
                best = (j, c, se, sp)
            if se >= 0.9:
                sens90 = c
    likely = best[1] if best else profile.likely_threshold
    possible = min(sens90 if sens90 is not None else likely, likely)
    return pts, likely, possible, best


def grouped_cv(X, y, groups, profile, k=5, seed=2026):
    """Out-of-fold estimate: patients (groups) are split into k folds, the whole fit (weights AND thresholds)
    is repeated on k-1 folds and applied to the held-out fold. Returns metrics at the Likely threshold, or
    {"note": ...} when there are too few patients / a fold has one class only."""
    ids = sorted(set(groups))
    k = min(k, len(ids))
    if k < 2:
        return {"note": "Too few patients for cross-validation."}
    rng = random.Random(seed)
    rng.shuffle(ids)
    fold = {g: i % k for i, g in enumerate(ids)}
    pairs = []
    for f in range(k):
        tr = [i for i, g in enumerate(groups) if fold[g] != f]
        te = [i for i, g in enumerate(groups) if fold[g] == f]
        ytr = [y[i] for i in tr]
        if len(set(ytr)) < 2:
            return {"note": "A training fold had only positives or only negatives; cross-validation skipped."}
        pts, likely, _p, _b = _fit_points([X[i] for i in tr], ytr, profile)
        for i in te:
            s = sum(p * x for p, x in zip(pts, X[i]))
            pairs.append((s >= likely and s > 0, bool(y[i])))
    m = metrics(pairs)
    return {"folds": k, "n": m["N"], "Sensitivity": m["Sensitivity"][0], "Specificity": m["Specificity"][0],
            "PPV": m["PPV"][0], "Sensitivity CI": m["Sensitivity"][1:], "Specificity CI": m["Specificity"][1:]}


# --------------------------------------------------------------------------- #
# Learned-profile provenance (1.8.8, F9)
# --------------------------------------------------------------------------- #
PROFILE_PROVENANCE_VERSION = "1"


def _patient_salt():
    """A random per-installation salt in Accio's protected area: patient hashes cannot be reversed or compared
    with another installation's. Returns (salt, salt id); the salt itself is never written into a profile."""
    import secrets as _secrets
    from .transact import _private_dir, data_root
    p = _private_dir(data_root()) / "patient-hash-salt.txt"
    if not p.exists():
        p.write_text(_secrets.token_hex(32), encoding="utf-8")
    salt = p.read_text(encoding="utf-8").strip()
    return salt, hashlib.sha256(("id|" + salt).encode()).hexdigest()[:12]


def patient_hashes(keys) -> list:
    salt, _sid = _patient_salt()
    return sorted({hashlib.sha256((salt + "|" + str(k)).encode("utf-8")).hexdigest()[:24] for k in keys})


def learned_provenance(matched, key, policy, profile, label_source, design_id="") -> dict:
    """What a learned profile records about its training: cohort size, salted patient hashes (no MRN), label
    source, design, configuration and version. Used to refuse validation on the training patients."""
    from . import __version__
    import datetime as _dt
    _salt, sid = _patient_salt()
    pk = [patient_key(r) for r, _ in matched]
    return {"kind": "learned profile", "provenance version": PROFILE_PROVENANCE_VERSION,
            "created": _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "accio version": __version__,
            "source profile": profile.name, "method": "logistic regression; patient-grouped cross-validation",
            "label source": label_source or "not recorded", "design id": design_id or "",
            "labels matched by": key, "duplicate policy": policy,
            "training reports": len(matched), "training positives": sum(1 for _r, t in matched if t),
            "training patients": len(set(pk)), "patient hash salt id": sid, "training patient hashes":
                patient_hashes(pk)}


def profile_provenance_status(profile) -> dict:
    """{"status": "not learned" | "verified" | "unverified", "text": ...} for the validation report."""
    prov = getattr(profile, "provenance", None) or {}
    learned = prov.get("kind") == "learned profile"
    looks_learned = str(getattr(profile, "name", "")).endswith("(learned)") or \
        "Weights learned" in str(getattr(profile, "description", ""))
    if learned and prov.get("training patient hashes") is not None:
        return {"status": "verified", "text": f"Learned profile; training cohort recorded ({prov.get('training patients')}"
                f" patients, labels: {prov.get('label source')})."}
    if looks_learned or learned:
        return {"status": "unverified", "text": "Learned profile made before Accio 1.8.8 (or its provenance is "
                "missing): its training patients are unknown, so overlap with the validation sample cannot be "
                "checked. Treat any validation of it as unverified."}
    return {"status": "not learned", "text": "Profile not learned from labels."}


def training_overlap(profile, results, labels, key, policy=DEFAULT_POLICY) -> dict:
    """How many validation patients were training patients of this learned profile.
    {"checked": bool, "overlap": n, "validation patients": m, "reason": ...}."""
    prov = getattr(profile, "provenance", None) or {}
    hashes = prov.get("training patient hashes")
    matched = match_labels(results, labels, key, policy)
    val_keys = {patient_key(r) for r, _ in matched}
    if hashes is None:
        return {"checked": False, "overlap": 0, "validation patients": len(val_keys), "reason": "no provenance"}
    _salt, sid = _patient_salt()
    if prov.get("patient hash salt id") != sid:
        return {"checked": False, "overlap": 0, "validation patients": len(val_keys),
                "reason": "the profile was learned on another Accio installation (different hash salt)"}
    n = len(set(patient_hashes(val_keys)) & set(hashes))
    return {"checked": True, "overlap": n, "validation patients": len(val_keys), "reason": ""}


def learn_weights(results, labels, key, profile, policy=DEFAULT_POLICY, label_source=None, design_id=""):
    """Fit concept weights on labelled reports; return a suggested profile dict and a summary.
    summary["cv"] is the patient-grouped out-of-fold estimate; the final weights are fitted on all labels and
    their in-sample fit is NOT a validation."""
    matched = match_labels(results, labels, key, policy)
    names = [c.name for c in profile.concepts]
    X = [_features(r, names) for r, _ in matched]
    y = [1 if t else 0 for _, t in matched]
    if len(set(y)) < 2 or len(y) < 10:
        raise ValueError("Need at least 10 labelled reports including both positives and negatives.")
    pts, likely, possible, best = _fit_points(X, y, profile)
    cv = grouped_cv(X, y, [patient_key(r) for r, _ in matched], profile)
    d = profile.to_dict()
    d["name"] = f"{profile.name} (learned)"
    d["description"] = (f"Weights learned by logistic regression from {len(y)} labelled reports "
                        f"({sum(y)} positive). Original profile: {profile.name}. " + profile.description)
    for c, p in zip(d["concepts"], pts):
        c["weight"] = p
    d["impression_bonus"] = 1.0      # thresholds were fitted on unboosted scores
    d["likely_threshold"] = round(likely, 2)
    d["possible_threshold"] = round(possible, 2)
    summary = {"n": len(y), "positives": sum(y),
               "weights": list(zip(names, [c.weight for c in profile.concepts], pts)),
               "likely": d["likely_threshold"], "possible": d["possible_threshold"],
               "youden": best, "cv": cv,
               "note": "Weights and thresholds were fitted on these labels; the cross-validated figures "
                       "(patients kept together in one fold) estimate performance on new patients. Validate "
                       "the saved profile on a separate labelled sample before reporting it."}
    d["description"] += (f" Cross-validated ({cv['folds']}-fold by patient): sensitivity {cv['Sensitivity']:.2f}, "
                         f"specificity {cv['Specificity']:.2f} at the Likely threshold."
                         if cv.get("folds") else "")
    d["provenance"] = learned_provenance(matched, key, policy, profile, label_source, design_id)
    return d, summary
