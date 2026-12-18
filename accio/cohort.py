"""Patient-level views of an analysed cohort, for any interface (1.10).

Built only from existing rules: patient identity is the normalised MRN (research.norm_id); the patient's class is
eligibility.representative (HIGHEST, as in the Excel results); duplicates and research exclusions come from
eligibility.exclusion_reason; follow-up, per-location measurement series and Increased / Decreased / Stable come
from followup.py, unchanged. Nothing here classifies, matches lesions or computes a trend itself.

Patients are addressed by an opaque key (a keyed hash of the normalised MRN with a per-session secret), so an MRN
never has to appear in a URL. Reports without an MRN are "unresolved identity": they are listed, never merged.
"""
from __future__ import annotations

import hashlib
import hmac
from collections import defaultdict

from .corrections import effective, report_key
from .eligibility import DEFAULT_POLICY, RANK, exclusion_reason, representative
from .research import date_key, norm_id

NO_MRN = "__no_mrn__"
GROWTH_NOTE = ("Increased / Decreased / Stable compare the first and last measured values of a lesion with a "
               "tolerance (the larger of the measurement's minimum change and the stable margin, % of the first "
               "value). They are Accio's automated comparison of the numbers written in the reports, not "
               "independently validated clinical growth criteria.")
MATCH_NOTE = ("Lesions are followed by the location written in each report. A series marked 'uncertain match' "
              "includes reports that gave no side or no location and were joined to the only matching location "
              "on record; check those reports.")


def patient_key(secret: bytes, mrn) -> str:
    n = norm_id(mrn or "")
    return NO_MRN if not n else hmac.new(secret, n.encode("utf-8"), hashlib.sha256).hexdigest()[:16]


def warnings_of(r) -> list:
    """Data-quality notes of one report (what the reader should know before trusting it)."""
    w = []
    if not str(r.meta.get("MRN") or "").strip():
        w.append("no MRN (identity unresolved)")
    st = r.meta.get("Date status")
    if not date_key(r.meta.get("Report date", "")):
        w.append(f"date {st or 'missing'}")
    elif st and st not in ("ok", "valid"):
        w.append(f"date {st}")
    if r.meta.get("Extraction status"):
        w.append(f"extraction: {r.meta['Extraction status']}")
    if r.meta.get("Classification note"):
        w.append(r.meta["Classification note"])
    return w


def _points(values_text):
    """'3 (2021-05-23) → 4 (2022-01-02)' (the Follow-up sheet's column) -> [[date, value], ...] for a chart."""
    out = []
    for part in str(values_text or "").split(" → "):
        v, _, rest = part.partition(" (")
        try:
            out.append([rest.rstrip(")"), float(v)])
        except ValueError:
            continue
    return out


class Cohort:
    """Index of one analysed cohort (results are read, never changed)."""

    def __init__(self, results, secret: bytes, policy=DEFAULT_POLICY, profile=None, stable_pct=10.0):
        self.results, self.secret, self.policy, self.profile, self.stable_pct = results, secret, policy, profile, \
            stable_pct
        self.by_patient = defaultdict(list)
        self.mrn_of = {}
        for i, r in enumerate(results):
            k = patient_key(secret, r.meta.get("MRN"))
            self.by_patient[k].append(i)
            if k != NO_MRN:
                self.mrn_of.setdefault(k, str(r.meta.get("MRN")))
        self.by_report = {report_key(r): i for i, r in enumerate(results)}
        self._rows = None

    # ------------------------------------------------------------------ patient table
    def _row(self, k, idx, corr):
        rs = [self.results[i] for i in idx]
        elig = [r for r in rs if not exclusion_reason(r, self.policy)]
        rep = representative(elig) if elig else None
        dates = sorted(d for d in (date_key(r.meta.get("Report date", "")) for r in rs) if d)
        warn = sorted({w for r in rs for w in warnings_of(r)})
        corrected = sum(1 for (rk, _f, _m) in corr if rk in {report_key(r) for r in rs})
        return {
            "key": k, "mrn": self.mrn_of.get(k, ""), "unresolved": k == NO_MRN, "reports": len(rs),
            "eligible_reports": len(elig),
            "classification": rep.classification if rep else "",
            "score": rep.score if rep else None,
            "first_date": dates[0] if dates else "", "last_date": dates[-1] if dates else "",
            "duplicates": sum(1 for r in rs if r.meta.get("Duplicate")),
            "sources": sorted({str(r.meta.get("Source input")) for r in rs if r.meta.get("Source input")}),
            "measures": sorted({m.split(" @ ")[0] for r in rs for m in r.measures}),
            "warnings": warn, "corrections": corrected,
        }

    def rows(self, corrections=()):
        corr = effective(corrections)
        return [self._row(k, idx, corr) for k, idx in self.by_patient.items()]

    def table(self, corrections=(), q="", cls="", warnings_only=False, sort="classification", desc=True,
              offset=0, limit=100):
        rows = self.rows(corrections)
        ql = q.strip().lower()
        if ql:
            rows = [r for r in rows if ql in r["mrn"].lower() or any(ql in s.lower() for s in r["sources"])
                    or any(ql in w for w in r["warnings"]) or ql in r["classification"].lower()]
        if cls:
            rows = [r for r in rows if r["classification"] == cls]
        if warnings_only:
            rows = [r for r in rows if r["warnings"] or r["unresolved"]]
        keyf = {"classification": lambda r: (RANK.get(r["classification"], -1), r["score"] or 0),
                "mrn": lambda r: r["mrn"], "reports": lambda r: r["reports"], "last_date": lambda r: r["last_date"],
                "first_date": lambda r: r["first_date"]}.get(sort, lambda r: r["mrn"])
        rows.sort(key=keyf, reverse=desc)
        counts = {c: sum(1 for r in rows if r["classification"] == c) for c in ("Likely", "Possible", "Unlikely")}
        return {"total": len(rows), "counts": counts, "rows": rows[offset:offset + limit]}

    # ------------------------------------------------------------------ one patient
    def report_view(self, i, corrections=()):
        r = self.results[i]
        eff = effective(corrections)
        k = report_key(r)
        return {
            "report_key": k, "report_id": r.report_id, "source": r.source, "date": r.meta.get("Report date", ""),
            "accession": r.meta.get("Accession", ""), "exam": r.meta.get("Exam", ""),
            "classification": r.classification, "score": r.score, "requirement_met": r.requirement_met,
            "duplicate": r.meta.get("Duplicate", ""), "excluded": exclusion_reason(r, self.policy),
            "source_input": r.meta.get("Source input", ""), "warnings": warnings_of(r),
            "measures": dict(r.measures),
            "measure_evidence": [{"measurement": e.get("Measurement"), "value": e.get("Value"), "unit": e.get("Unit"),
                                  "location": e.get("Location"), "location_from": e.get("Location from"),
                                  "sentence": e.get("Sentence")}
                                 for e in (r.measure_evidence or []) if isinstance(e, dict)],
            "hits": [{"concept": h.concept, "term": h.term, "status": h.status, "sentence": h.sentence,
                      "section": h.section, "contribution": h.contribution, "change": h.change}
                     for h in r.hits],
            "text": r.text,
            "corrections": [c for (rk, _f, _m), c in eff.items() if rk == k],
        }

    def patient(self, k, corrections=()):
        if k not in self.by_patient:
            return None
        idx = self.by_patient[k]
        order = sorted(idx, key=lambda i: (date_key(self.results[i].meta.get("Report date", "")) == "",
                                           date_key(self.results[i].meta.get("Report date", "")), i))
        corr = effective(corrections)
        return {"summary": self._row(k, idx, corr),
                "reports": [self.report_view(i, corrections) for i in order]}

    def timeline(self, k):
        """Longitudinal view: the patient's reports in date order and, for each profile measurement, the series
        and trend exactly as followup.measurement_followup computes them for the Follow-up sheet."""
        from .followup import measurement_followup, timeline as fu_timeline
        if k not in self.by_patient or k == NO_MRN:
            return None
        rs = [self.results[i] for i in self.by_patient[k]]
        mrows = measurement_followup(rs, self.profile, self.stable_pct, policy=self.policy) if self.profile else []
        visits = fu_timeline(rs, self.profile, policy=self.policy) if self.profile else []
        series = []
        for d in mrows:
            note = d.get("Note", "")
            loc = d.get("Location")
            series.append({
                "measurement": d["Measurement"], "location": loc,
                "match": ("not matched (no location given)" if loc == "location not stated"
                          else "uncertain match" if note else "confirmed by location" if loc else "single series"),
                "note": note, "trend": d["Trend"], "tolerance": d["Stable if within"],
                "first": [d["First date"], d["First value"]], "last": [d["Last date"], d["Last value"]],
                "change": d["Change"], "change_pct": d["Change %"], "months": d["Months between"],
                "values": d["Values in date order"], "points": _points(d["Values in date order"]),
                "reports_measured": d["Reports measured"],
                "new_after_first": d.get("New after first report", ""),
            })
        undated = [report_key(r) for r in rs if not date_key(r.meta.get("Report date", ""))]
        return {"series": series, "visits": [{kk: v for kk, v in x.items() if kk != "MRN"} for x in visits],
                "undated_reports": undated, "stable_pct": self.stable_pct, "growth_note": GROWTH_NOTE,
                "match_note": MATCH_NOTE}
