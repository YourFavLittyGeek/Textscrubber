"""Duplicate reports and follow-up over time.

Duplicates (checked before analysis, within each patient):
  * the same patient (MRN compared without spaces / leading zeros) with the same report text
    (case, spacing and punctuation ignored)                                   -> "Exact duplicate"
  * the same accession number with different text: an edited or addended version; the longest text
    is kept as the final report                                               -> "Earlier version"
  * the same patient and date where one text is wholly contained in the other -> "Earlier version"
  The same MRN on different dates is NOT a duplicate: it is follow-up imaging.

Follow-up: each patient's reports are put in date order, then
  * every profile measurement (size, count, grade ...) gives first -> last value, change, % change,
    change per year and a trend: Increased / Decreased / Stable / Fluctuating / Single measurement;
  * every concept gives New / Resolved / Persistent / Absent, plus the change words the radiologist
    used ("increased", "decreased", "stable" ...);
  * the patient's classification path (e.g. Unlikely -> Likely).
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date

from .research import date_key, norm_id

DUP_COL = "Duplicate"
TRENDS = ("Increased", "Decreased", "Stable", "Fluctuating", "Single measurement")
STABLE_PCT_DEFAULT = 10.0


def _norm_text(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (t or "").lower())


def _row_of(src: str) -> str:
    m = re.search(r"row (\d+)$", src or "")
    return f"row {m.group(1)}" if m else (src or "")


def find_duplicates(reports):
    """reports: list of (id, source, text, meta). Returns {index: (status, index_of_kept_report)}."""
    groups = defaultdict(list)
    for i, rep in enumerate(reports):
        meta = rep[3] if len(rep) > 3 else {}
        groups[norm_id(meta.get("MRN", "")) if meta.get("MRN") else ""].append(i)
    dup: dict[int, tuple[str, int]] = {}
    for _mrn, idx in groups.items():
        # 1. identical text
        seen: dict[str, int] = {}
        for i in idx:
            k = _norm_text(reports[i][2])
            if k in seen:
                dup[i] = ("Exact duplicate", seen[k])
            else:
                seen[k] = i
        live = [i for i in idx if i not in dup]
        # 2. same accession, different text: keep the longest (the final / addended version)
        by_acc = defaultdict(list)
        for i in live:
            acc = str((reports[i][3] if len(reports[i]) > 3 else {}).get("Accession", "")).strip()
            if acc:
                by_acc[acc.upper()].append(i)
        for acc, members in by_acc.items():
            if len(members) > 1:
                keep = max(members, key=lambda i: (len(reports[i][2]), i))
                for i in members:
                    if i != keep:
                        dup[i] = ("Earlier version (same accession)", keep)
        live = [i for i in idx if i not in dup]
        # 3. same patient and date, one text inside the other (report later amended)
        if _mrn:
            by_date = defaultdict(list)
            for i in live:
                d = date_key((reports[i][3] if len(reports[i]) > 3 else {}).get("Report date", ""))[:10]
                if d:
                    by_date[d].append(i)
            for members in by_date.values():
                members.sort(key=lambda i: -len(reports[i][2]))
                texts = {i: _norm_text(reports[i][2]) for i in members}
                for a_pos, a in enumerate(members):
                    if a in dup:
                        continue
                    for b in members[a_pos + 1:]:
                        if b not in dup and texts[b] and texts[b] in texts[a]:
                            dup[b] = ("Earlier version (same date, text contained)", a)
    return dup


def apply_duplicates(reports, mode="remove"):
    """mode: 'remove' (default), 'mark' or 'keep'. Returns (reports, removed_rows, counts).
    removed_rows: [(source, meta, status, kept_source)] for the Duplicates sheet."""
    if mode == "keep":
        return list(reports), [], {}
    reports = list(reports)
    dup = find_duplicates(reports)
    counts = defaultdict(int)
    removed = []
    out = []
    for i, rep in enumerate(reports):
        if i in dup:
            status, k = dup[i]
            counts[status] += 1
            kept_src = reports[k][1]
            if mode == "remove":
                removed.append((rep[1], dict(rep[3]) if len(rep) > 3 else {}, status, kept_src))
                continue
            meta = dict(rep[3]) if len(rep) > 3 else {}
            meta[DUP_COL] = f"{status} of {_row_of(kept_src)}"
            rep = (rep[0], rep[1], rep[2], meta)
        out.append(rep)
    return out, removed, dict(counts)


# --------------------------------------------------------------------------- #
# Follow-up over time
# --------------------------------------------------------------------------- #
def _as_date(s):
    try:
        return date.fromisoformat(s[:10])
    except (TypeError, ValueError):
        return None


def _patients(results):
    """{patient key: (display MRN, [results in date order])}; marked duplicates are left out."""
    by = defaultdict(list)
    shown = {}
    for n, r in enumerate(results):
        if r.meta.get(DUP_COL):
            continue
        raw = r.meta.get("MRN") or ""
        if not raw:
            continue
        k = norm_id(raw)
        shown.setdefault(k, raw)
        by[k].append((date_key(r.meta.get("Report date", "")), n, r))
    return {k: (shown[k], [r for _d, _n, r in sorted(v, key=lambda t: (t[0] == "", t[0], t[1]))])
            for k, v in by.items()}


def trend(values, tol):
    """values in date order. Stable if every change is within tol."""
    if len(values) < 2:
        return "Single measurement"
    steps = [b - a for a, b in zip(values, values[1:])]
    up = any(s > tol for s in steps)
    down = any(s < -tol for s in steps)
    net = values[-1] - values[0]
    if up and down:
        if abs(net) <= tol:
            return "Fluctuating"
        return "Increased" if net > 0 else "Decreased"
    if up or net > tol:
        return "Increased"
    if down or net < -tol:
        return "Decreased"
    return "Stable"


def _location_series(rs, m):
    """{location label: [(date, value, result)]} for one patient and one measurement followed by location.
    A report that gives no location ("the aneurysm is now 8 mm") is added to the patient's only known location;
    "MCA" without a side joins "Right MCA" when that is the only MCA on record. Otherwise it stays separate."""
    from .engine import LOC_UNKNOWN
    pre = f"{m.name} @ "
    series = defaultdict(list)
    for r in rs:
        for k, v in r.measures.items():
            if k.startswith(pre):
                series[k[len(pre):]].append((r.meta.get("Report date", ""), v, r))
    notes = defaultdict(set)
    known = [k for k in series if k != LOC_UNKNOWN]
    for k in list(known):
        if " " not in k or k.split(" ", 1)[0] not in ("Left", "Right", "Bilateral"):
            sided = [x for x in known if x != k and x.split(" ", 1)[-1] == k
                     and x.split(" ", 1)[0] in ("Left", "Right", "Bilateral")]
            if len(sided) == 1:
                series[sided[0]] += series.pop(k)
                notes[sided[0]].add("includes reports without a side")
    known = [k for k in series if k != LOC_UNKNOWN]
    if LOC_UNKNOWN in series and len(known) == 1:
        series[known[0]] += series.pop(LOC_UNKNOWN)
        notes[known[0]].add("includes reports without a location")
    for k in series:
        series[k].sort(key=lambda t: (date_key(t[0]) == "", date_key(t[0])))
    return series, notes


def _row(mrn, m, series, rs, stable_pct, location=None, note=""):
    vals = [v for _d, v, _r in series]
    first, last = series[0], series[-1]
    tol = max(m.min_change, abs(first[1]) * stable_pct / 100.0)
    change = round(last[1] - first[1], 2)
    pct = round(100.0 * change / first[1], 1) if first[1] else ""
    d0, d1 = _as_date(date_key(first[0])), _as_date(date_key(last[0]))
    months = round((d1 - d0).days / 30.44, 1) if d0 and d1 else ""
    per_year = round(change / (months / 12.0), 2) if months not in ("", 0) else ""
    row = {"MRN": mrn, "Measurement": m.name}
    if location is not None:
        row["Location"] = location
    first_report = date_key(rs[0].meta.get("Report date", ""))
    row.update({
        "Reports measured": len(series), "Reports for patient": len(rs),
        "First date": first[0], "First value": first[1], "Last date": last[0], "Last value": last[1],
        "Change": change, "Change %": pct, "Months between": months, "Change per year": per_year,
        "Largest": max(vals), "Smallest": min(vals), "Trend": trend(vals, tol),
        "Stable if within": round(tol, 2),
        "Values in date order": " → ".join(f"{v:g}" + (f" ({d})" if d else "") for d, v, _r in series),
        "Last accession": last[2].meta.get("Accession", ""),
    })
    if location is not None:
        row["New after first report"] = "yes" if first_report and date_key(first[0]) > first_report else ""
        row["Note"] = note
    return row


def measurement_followup(results, profile, stable_pct=STABLE_PCT_DEFAULT):
    """One row per patient and measurement, or per patient, measurement and location (each aneurysm)."""
    rows = []
    for _k, (mrn, rs) in _patients(results).items():
        for m in getattr(profile, "measurements", []):
            if getattr(m, "loc_res", None):
                series, notes = _location_series(rs, m)
                for loc in sorted(series):
                    rows.append(_row(mrn, m, series[loc], rs, stable_pct, loc, "; ".join(sorted(notes[loc]))))
                continue
            series = [(r.meta.get("Report date", ""), r.measures[m.name], r) for r in rs if m.name in r.measures]
            if series:
                rows.append(_row(mrn, m, series, rs, stable_pct))
    order = {t: i for i, t in enumerate(TRENDS)}
    rows.sort(key=lambda d: (order[d["Trend"]], d["MRN"], d["Measurement"], d.get("Location", "")))
    return rows


def _concept_state(r, concept):
    hits = [h for h in r.hits if h.concept == concept and not h.other_person]
    if any(not h.negated for h in hits):
        return "present"
    if hits:
        return "negated"
    return "absent"


def finding_followup(results, profile):
    """One row per patient with 2+ reports and per concept mentioned at least once."""
    rows = []
    for _k, (mrn, rs) in _patients(results).items():
        if len(rs) < 2:
            continue
        for c in profile.concepts:
            states = [_concept_state(r, c.name) for r in rs]
            if all(s == "absent" for s in states):
                continue
            first_present = next((i for i, s in enumerate(states) if s == "present"), None)
            if states[-1] == "present":
                status = "New" if states[0] != "present" else "Persistent"
            elif first_present is not None:
                status = "Resolved" if states[-1] == "negated" else "Not mentioned last"
            else:
                status = "Absent (negated)"
            words = [h.change for r in rs for h in r.hits if h.concept == c.name and h.change and not h.negated]
            rows.append({
                "MRN": mrn, "Concept": c.name, "Reports": len(rs), "Status": status,
                "First present": rs[first_present].meta.get("Report date", "") if first_present is not None else "",
                "Last report": rs[-1].meta.get("Report date", ""),
                "Path": " → ".join({"present": "yes", "negated": "no", "absent": "–"}[s] for s in states),
                "Change words used": ", ".join(f"{w} ×{words.count(w)}" for w in dict.fromkeys(words)),
            })
    order = {"New": 0, "Resolved": 1, "Persistent": 2, "Not mentioned last": 3, "Absent (negated)": 4}
    rows.sort(key=lambda d: (order[d["Status"]], d["MRN"], d["Concept"]))
    return rows


def timeline(results, profile):
    """Every report of patients seen more than once, in date order, with the change since the previous one."""
    names = [m.name for m in getattr(profile, "measurements", [])]
    rows = []
    for _k, (mrn, rs) in _patients(results).items():
        if len(rs) < 2:
            continue
        prev = {}
        for i, r in enumerate(rs, 1):
            d = {"MRN": mrn, "Visit": i, "Report date": r.meta.get("Report date", ""),
                 "Accession": r.meta.get("Accession", ""), "Exam": r.meta.get("Exam", ""),
                 "Classification": r.classification, "Score": r.score}
            for n in names:
                locs = "; ".join(f"{k.split(' @ ', 1)[1]} {v:g}" for k, v in r.measures.items()
                                 if k.startswith(n + " @ "))
                if locs:
                    d[f"{n} by location"] = locs
                v = r.measures.get(n, "")
                d[n] = v
                d[f"{n} Δ"] = round(v - prev[n], 2) if v != "" and n in prev else ""
                if v != "":
                    prev[n] = v
            d["Change words"] = ", ".join(dict.fromkeys(f"{h.concept}: {h.change}" for h in r.hits
                                                        if h.change and not h.negated))
            d["Source"] = r.source
            rows.append(d)
    return rows


def class_paths(results):
    """{display MRN: 'Unlikely → Possible → Likely'} for patients with 2+ reports."""
    return {mrn: " → ".join(r.classification for r in rs)
            for _k, (mrn, rs) in _patients(results).items() if len(rs) > 1}


def followup_summary(mrows, frows):
    out = defaultdict(lambda: defaultdict(int))
    for d in mrows:
        out[d["Measurement"]][d["Trend"]] += 1
    for d in frows:
        out[d["Concept"]][d["Status"]] += 1
    return out
