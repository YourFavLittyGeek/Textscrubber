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
    """Text compared for duplicates: Unicode NFKC, case-folded, whitespace collapsed, and only punctuation
    and symbols treated as insignificant. Letters of every script (Arabic, accented French ...) and all digits
    are kept, and a decimal point between digits is kept ("1.5 mm" differs from "15 mm"). Before 1.8.1 every
    non-ASCII letter was deleted, so two Arabic reports could compare equal."""
    import unicodedata
    s = unicodedata.normalize("NFKC", t or "").casefold()
    s = re.sub(r"(?<=\d)[.,](?=\d)", "\u2024", s)            # keep decimal separators (as one mark)
    out = []
    for ch in s:
        cat = unicodedata.category(ch)
        if ch == "\u2024" or cat[0] in "LN" or cat in ("Mn", "Mc"):
            out.append(ch)
        else:                      # spaces, punctuation and symbols separate words, nothing more
            out.append(" ")
    s = " ".join("".join(out).split())
    return re.sub(r"(?<=\d) (?=[^\W\d_])", "", s)          # "5 mm" = "5mm"; "1 5" stays apart from "15"


def _row_of(src: str) -> str:
    m = re.search(r"row (\d+)$", src or "")
    return f"row {m.group(1)}" if m else (src or "")



# Statuses. Only CONFIRMED ones may be removed (and only when the user chooses Remove); the rest are flags for a
# human to check. Report text alone never proves two reports belong to the same patient.
CONFIRMED = ("Exact duplicate (same patient, date and text)",
             "Earlier version (same accession, same patient)",
             "Earlier version (same patient and date, text contained in a later version)",
             "Identical file")
FLAGS = ("Identical file filed under different MRNs (check)",
         "Same text as another report of this patient on a different date (kept: follow-up)",
         "Same text as another report of this patient, date missing (check)",
         "Same accession number but different MRN (check)",
         "Identical text, MRN missing (check; not removed)",
         "Identical text in a different patient (template?; not removed)")
CHECK_COL = "Duplicate check"


def _meta(rep):
    return rep[3] if len(rep) > 3 else {}


def _pid(rep):
    """Normalised MRN, or None. A missing MRN is unknown identity - it never matches another missing MRN."""
    raw = str(_meta(rep).get("MRN") or "").strip()
    return norm_id(raw) if raw else None


def find_duplicates(reports):
    """reports: list of (id, source, text, meta). Returns {index: (status, index_of_kept_report)} covering both
    confirmed duplicates (CONFIRMED) and flags for review (FLAGS)."""
    out: dict[int, tuple[str, int]] = {}

    def mark(i, status, k):
        if i not in out or (out[i][0] in FLAGS and status in CONFIRMED):
            out[i] = (status, k)

    # 1. identical file content (folder input): same bytes = same document, whatever its name
    by_hash = defaultdict(list)
    for i, rep in enumerate(reports):
        h = _meta(rep).get("File SHA-256")
        if h:
            by_hash[h].append(i)
    for members in by_hash.values():
        for i in members[1:]:
            # the same bytes are the same document, but only a compatible identity confirms it: two MRNs that
            # differ mean the file was filed under two patients, which a person must resolve
            a, b = _pid(reports[members[0]]), _pid(reports[i])
            mark(i, "Identical file" if a == b else "Identical file filed under different MRNs (check)", members[0])

    # 2. same accession number
    by_acc = defaultdict(list)
    for i, rep in enumerate(reports):
        acc = str(_meta(rep).get("Accession", "")).strip().upper()
        if acc and i not in out:
            by_acc[acc].append(i)
    for members in by_acc.values():
        if len(members) < 2:
            continue
        pids = {_pid(reports[i]) for i in members} - {None}
        if len(pids) > 1:
            for i in members:
                mark(i, "Same accession number but different MRN (check)", members[0])
            continue
        if None in {_pid(reports[i]) for i in members}:
            continue        # cannot confirm the same patient; the text checks below still apply
        keep = max(members, key=lambda i: (len(reports[i][2]), i))   # final / addended version is longest
        for i in members:
            if i != keep:
                mark(i, "Earlier version (same accession, same patient)", keep)

    # 3. text within the same patient; 4. identical text without a usable identity
    by_text = defaultdict(list)
    for i, rep in enumerate(reports):
        k = _norm_text(rep[2])
        if k and i not in out:
            by_text[k].append(i)
    for members in by_text.values():
        if len(members) < 2:
            continue
        first_of_patient = {}
        for i in members:
            pid = _pid(reports[i])
            if pid is None:
                others = [j for j in members if j != i]
                mark(i, "Identical text, MRN missing (check; not removed)", others[0])
                continue
            if pid not in first_of_patient:
                first_of_patient[pid] = i
                continue
            k = first_of_patient[pid]
            d_i = date_key(_meta(reports[i]).get("Report date", ""))[:10]
            d_k = date_key(_meta(reports[k]).get("Report date", ""))[:10]
            if d_i and d_k and d_i == d_k:
                mark(i, "Exact duplicate (same patient, date and text)", k)
            elif d_i and d_k:
                mark(i, "Same text as another report of this patient on a different date (kept: follow-up)", k)
            else:
                mark(i, "Same text as another report of this patient, date missing (check)", k)
        if len(first_of_patient) > 1:
            firsts = sorted(first_of_patient.values())
            for i in firsts[1:]:
                mark(i, "Identical text in a different patient (template?; not removed)", firsts[0])

    # 5. same patient and date, one text wholly inside another (report amended later)
    by_day = defaultdict(list)
    for i, rep in enumerate(reports):
        pid = _pid(rep)
        d = date_key(_meta(rep).get("Report date", ""))[:10]
        if pid and d and (i not in out or out[i][0] in FLAGS):
            by_day[(pid, d)].append(i)
    for members in by_day.values():
        members.sort(key=lambda i: -len(reports[i][2]))
        texts = {i: _norm_text(reports[i][2]) for i in members}
        for pos, a in enumerate(members):
            if a in out and out[a][0] in CONFIRMED:
                continue
            for b in members[pos + 1:]:
                if texts[b] and texts[b] != texts[a] and texts[b] in texts[a]:
                    mark(b, "Earlier version (same patient and date, text contained in a later version)", a)
    return out


def apply_duplicates(reports, mode="mark"):
    """mode: 'mark' (default: every report kept, statuses in the 'Duplicate' / 'Duplicate check' columns),
    'remove' (confirmed duplicates moved to the Duplicates sheet, flags kept) or 'keep' (no checks).
    Returns (reports, removed_rows, counts); removed_rows: [(source, meta, status, kept_source)]."""
    if mode == "keep":
        return list(reports), [], {}
    reports = list(reports)
    found = find_duplicates(reports)
    counts = defaultdict(int)
    removed, out = [], []
    for i, rep in enumerate(reports):
        if i in found:
            status, k = found[i]
            counts[status] += 1
            kept_src = reports[k][1]
            if status in CONFIRMED and mode == "remove":
                removed.append((rep[1], dict(_meta(rep)), status, kept_src))
                continue
            meta = dict(_meta(rep))
            meta[DUP_COL if status in CONFIRMED else CHECK_COL] = f"{status}: {_row_of(kept_src)}"
            meta["Duplicate group"] = _row_of(kept_src)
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


def _patients(results, policy=None):
    """{patient key: (display MRN, [results in date order])}; only reports eligible under the duplicate policy
    (eligibility.py) take part."""
    from .eligibility import DEFAULT_POLICY
    policy = policy or DEFAULT_POLICY
    by = defaultdict(list)
    shown = {}
    from .eligibility import eligible
    for n, r in enumerate(eligible(results, policy)):
        raw = r.meta.get("MRN") or ""
        if not raw:
            continue
        d = date_key(r.meta.get("Report date", ""))
        if not d:                 # no valid date: its place in time is unknown, so it is not put in an order
            continue
        k = norm_id(raw)
        shown.setdefault(k, raw)
        by[k].append((d, n, r))
    return {k: (shown[k], [r for _d, _n, r in sorted(v, key=lambda t: (t[0], t[1]))])
            for k, v in by.items()}


def undated_in_followup(results, policy=None):
    """Eligible reports of patients with an MRN that are left out of follow-up because their date is missing,
    ambiguous or invalid: [(result, reason)]."""
    from .eligibility import DEFAULT_POLICY, eligible
    out = []
    for r in eligible(results, policy or DEFAULT_POLICY):
        if (r.meta.get("MRN") or "") and not date_key(r.meta.get("Report date", "")):
            out.append((r, "date " + (r.meta.get("Date status") or "missing") + ": left out of follow-up order"))
    return out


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
