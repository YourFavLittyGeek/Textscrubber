"""Manual corrections: a separate, attributable overlay on Accio's original output (1.10).

A correction never changes an automated result. It is a record kept beside the results:
  original value (as Accio produced it), corrected value, reviewer, time, report identity, project identity,
  profile and Accio version, and the reason when one is given.
Corrections can be withdrawn (a new record that cancels an earlier one); nothing is ever deleted or edited.

What can be corrected: the classification, a measurement value, the report date and the MRN of a report.
Corrected values are shown separately ("corrected results") and are NEVER used for learning, validation,
sampling or the reference standard: those use the automated results and the reviewers' labels only. Nothing in
services.py or research.py reads this module.
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone

from . import __version__

CLASSES = ("Likely", "Possible", "Unlikely")
FIELDS = ("Classification", "Measurement", "Report date", "MRN")


class CorrectionError(ValueError):
    """The correction cannot be recorded (unknown report, field or value); nothing was recorded."""


def profile_digest(profile) -> str:
    """Fingerprint of the profile the corrected result came from (its full definition)."""
    if profile is None:
        return ""
    import json
    return hashlib.sha256(json.dumps(profile.to_dict(), sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def report_key(r) -> str:
    """A stable identity for one report in a project: source + report ID, hashed so the key itself carries no
    identifier (it is safe in a URL or log)."""
    return hashlib.sha256(f"{r.source}\x1f{r.report_id}".encode("utf-8")).hexdigest()[:16]


def index_results(results) -> dict:
    return {report_key(r): r for r in results}


def original_value(r, field, measurement=""):
    if field == "Classification":
        return r.classification
    if field == "Measurement":
        return r.measures.get(measurement, "")
    if field == "Report date":
        return r.meta.get("Report date", "")
    if field == "MRN":
        return r.meta.get("MRN", "")
    raise CorrectionError(f"Unknown field: {field}")


def _clean_value(field, value):
    if field == "Classification":
        if value not in CLASSES:
            raise CorrectionError("A corrected classification must be Likely, Possible or Unlikely.")
        return value
    if field == "Measurement":
        try:
            v = float(value)
        except (TypeError, ValueError):
            raise CorrectionError("A corrected measurement must be a number.") from None
        if not (0 <= v < 10000):
            raise CorrectionError("A corrected measurement must be between 0 and 10000.")
        return v
    if field == "Report date":
        from .research import date_key
        d = date_key(str(value or ""))
        if not d:
            raise CorrectionError("The corrected date could not be read; use e.g. 2021-03-31.")
        return d
    v = str(value or "").strip()
    if not v:
        raise CorrectionError("The corrected value is empty.")
    return v


def make_correction(results_index, key, field, value, reviewer, *, project_id, profile=None, measurement="",
                    reason="", now=None) -> dict:
    """A new correction record (nothing is changed). results_index: index_results(results)."""
    r = results_index.get(key)
    if r is None:
        raise CorrectionError("That report is not in this project.")
    if field not in FIELDS:
        raise CorrectionError(f"Unknown field: {field}")
    if field == "Measurement":
        names = set(r.measures) | {m.name for m in getattr(profile, "measurements", [])}
        if measurement not in names:
            raise CorrectionError("Choose one of this report's measurements.")
    who = str(reviewer or "").strip()
    if not who:
        raise CorrectionError("Enter the reviewer's name or initials: every correction is attributed.")
    new = _clean_value(field, value)
    old = original_value(r, field, measurement)
    if str(new) == str(old):
        raise CorrectionError("The corrected value is the same as the original value.")
    return {
        "id": uuid.uuid4().hex, "type": "correction", "report_key": key, "report_id": r.report_id,
        "field": field, "measurement": measurement if field == "Measurement" else "",
        "original": old, "corrected": new, "reviewer": who, "reason": str(reason or "").strip(),
        "time": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
        "project_id": project_id, "profile": getattr(profile, "name", "") or "",
        "profile_digest": profile_digest(profile),
        "accio_version": __version__,
    }


def make_withdrawal(corrections, correction_id, reviewer, reason="", now=None) -> dict:
    target = next((c for c in corrections if c.get("id") == correction_id and c.get("type") == "correction"), None)
    if target is None:
        raise CorrectionError("No such correction.")
    if correction_id in withdrawn_ids(corrections):
        raise CorrectionError("This correction was already withdrawn.")
    who = str(reviewer or "").strip()
    if not who:
        raise CorrectionError("Enter the reviewer's name or initials.")
    return {"id": uuid.uuid4().hex, "type": "withdrawal", "withdraws": correction_id, "report_key":
            target["report_key"], "reviewer": who, "reason": str(reason or "").strip(),
            "time": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
            "project_id": target.get("project_id"), "accio_version": __version__}


def withdrawn_ids(corrections) -> set:
    return {c["withdraws"] for c in corrections if c.get("type") == "withdrawal"}


def active(corrections) -> list:
    """Corrections in force, oldest first; for the same report and field the latest one wins."""
    gone = withdrawn_ids(corrections)
    return [c for c in corrections if c.get("type") == "correction" and c["id"] not in gone]


def effective(corrections) -> dict:
    """{(report_key, field, measurement): correction} - the correction in force for each value."""
    out = {}
    for c in sorted(active(corrections), key=lambda c: c["time"]):
        out[(c["report_key"], c["field"], c.get("measurement", ""))] = c
    return out


def corrected_rows(results, corrections) -> list:
    """The corrected-results view: one row per report with the ORIGINAL and the CORRECTED value of every field
    side by side. The results themselves are not changed."""
    eff = effective(corrections)
    rows = []
    for r in results:
        k = report_key(r)
        row = {"report_key": k, "report_id": r.report_id, "source": r.source, "fields": {}}
        for f in ("Classification", "Report date", "MRN"):
            c = eff.get((k, f, ""))
            row["fields"][f] = {"original": original_value(r, f), "corrected": c["corrected"] if c else None,
                                "correction_id": c["id"] if c else None}
        for name, v in r.measures.items():
            c = eff.get((k, "Measurement", name))
            row["fields"][f"Measurement: {name}"] = {"original": v, "corrected": c["corrected"] if c else None,
                                                     "correction_id": c["id"] if c else None}
        for (kk, f, m), c in eff.items():          # a measurement added by a correction (none found originally)
            if kk == k and f == "Measurement" and f"Measurement: {m}" not in row["fields"]:
                row["fields"][f"Measurement: {m}"] = {"original": "", "corrected": c["corrected"],
                                                      "correction_id": c["id"]}
        row["corrected"] = any(v["corrected"] is not None for v in row["fields"].values())
        rows.append(row)
    return rows
