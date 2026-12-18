"""Write Accio results to a formatted Excel workbook."""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

try:  # rich text highlighting (openpyxl >= 3.1)
    from openpyxl.cell.rich_text import CellRichText, TextBlock
    from openpyxl.cell.text import InlineFont
    HAS_RICH = True
except Exception:  # pragma: no cover
    HAS_RICH = False

FILLS = {
    "Likely": PatternFill("solid", fgColor="C6EFCE"),
    "Possible": PatternFill("solid", fgColor="FFEB9C"),
    "Unlikely": PatternFill("solid", fgColor="F2F2F2"),
}
from . import __version__
from .research import patient_rollup, read_review_workbook, sha256_profile

NAVY = "1E2B4A"          # from the Accio icon
HEAD_FILL = PatternFill("solid", fgColor=NAVY)
HEAD_FONT = Font(bold=True, color="FFFFFF")
MAX_CELL = 32000  # Excel cell limit is 32767


TRUNC_NOTE = " … [Accio: truncated — longer than Excel's 32,767-character cell limit]"


def _clean(v):
    """Excel/XML cannot store control characters (vertical tab, NUL…); one such character used to make the
    whole export fail. Replace each with a space (same length, so highlight offsets stay valid) and mark
    truncation explicitly instead of cutting text silently."""
    if isinstance(v, str):
        v = ILLEGAL_CHARACTERS_RE.sub(" ", v)
        if len(v) > MAX_CELL:
            v = v[:MAX_CELL] + TRUNC_NOTE
    return v


def _append(ws, row):
    """Append one row. Text that starts with = must never become an Excel formula (report text is data).
    Only the new row is touched: the earlier version re-scanned the sheet (ws.max_row) after every row,
    so export time grew with the square of the number of reports (1,000 reports: 13 s)."""
    ws.append([_clean(v) for v in row])
    r = ws._current_row
    for i, v in enumerate(row, 1):
        if isinstance(v, str) and v.startswith("="):
            ws.cell(row=r, column=i).data_type = "s"


def _header(ws, cols, widths):
    _append(ws, cols)
    for i, w in enumerate(widths, 1):
        c = ws.cell(row=1, column=i)
        c.fill, c.font = HEAD_FILL, HEAD_FONT
        c.alignment = Alignment(vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"


def _highlighted(text, hits):
    cut = len(text) > MAX_CELL
    text = ILLEGAL_CHARACTERS_RE.sub(" ", text[:MAX_CELL])
    hits = [h for h in hits if h.end <= len(text)]
    if not HAS_RICH or not hits:
        return text + (TRUNC_NOTE if cut else "")
    pos = 0
    parts = []
    red = InlineFont(b=True, color="C00000")
    grey = InlineFont(strike=True, color="808080")
    orange = InlineFont(b=True, color="C65911")
    for h in sorted(hits, key=lambda h: h.start):
        if h.start < pos or h.end > len(text):
            continue
        if h.start > pos:
            parts.append(text[pos:h.start])
        font = grey if h.negated else (orange if (h.uncertain or h.section == "history") else red)
        parts.append(TextBlock(font, text[h.start:h.end]))
        pos = h.end
    if pos < len(text):
        parts.append(text[pos:])
    if cut:
        parts.append(TRUNC_NOTE)
    return CellRichText(*parts)


def _wcells(ws, values, fill=None, font=None, wrap_from=None, top=False):
    """Row of streaming (write-only) cells: cleaned text, never a formula, optional style."""
    out = []
    for i, v in enumerate(values, 1):
        rich = HAS_RICH and isinstance(v, CellRichText)
        c = WriteOnlyCell(ws, value=v if rich else _clean(v))
        if isinstance(v, str) and v.startswith("="):
            c.data_type = "s"
        f = fill(i) if callable(fill) else fill
        if f is not None:
            c.fill = f
        if font is not None:
            c.font = font
        if top or wrap_from:
            c.alignment = Alignment(vertical="top", wrap_text=bool(wrap_from and i >= wrap_from))
        out.append(c)
    return out


def _wheader(ws, cols, widths, n_rows):
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{max(n_rows, 1) + 1}"
    ws.append(_wcells(ws, cols, fill=HEAD_FILL, font=HEAD_FONT))


TREND_FILLS = {"Increased": PatternFill("solid", fgColor="F8CBAD"), "New": PatternFill("solid", fgColor="F8CBAD"),
               "Decreased": PatternFill("solid", fgColor="C6EFCE"), "Resolved": PatternFill("solid", fgColor="C6EFCE"),
               "Stable": PatternFill("solid", fgColor="DDEBF7"), "Persistent": PatternFill("solid", fgColor="DDEBF7"),
               "Fluctuating": PatternFill("solid", fgColor="FFEB9C")}


def _dict_sheet(wb, name, rows, widths=None, color_col=None, empty_note="Nothing to show."):
    """A sheet from a list of dicts, streamed; color_col is coloured by TREND_FILLS / FILLS."""
    ws = wb.create_sheet(name)
    if not rows:
        ws.append([empty_note])
        return ws
    cols = list(rows[0].keys())
    for d in rows[1:]:
        for k in d:
            if k not in cols:
                cols.append(k)
    w = widths or {}
    _wheader(ws, cols, [w.get(c, max(11, min(40, len(c) + 4))) for c in cols], len(rows))
    ci = cols.index(color_col) + 1 if color_col in cols else 0
    for d in rows:
        ws.append(_wcells(ws, [d.get(c, "") for c in cols],
                          fill=lambda i, d=d: (TREND_FILLS.get(d[color_col]) or FILLS.get(d[color_col]))
                          if i == ci else None))
    return ws


def _measure_cell(r, col):
    ms = getattr(r, "measures", {})
    if col.endswith(" by location"):
        name = col[:-len(" by location")]
        return "; ".join(f"{k.split(' @ ', 1)[1]} {v:g}" for k, v in ms.items() if k.startswith(name + " @ "))
    return ms.get(col, "")


def _median_iqr(vals):
    v = sorted(x for x in vals if isinstance(x, (int, float)))
    if not v:
        return ""

    def q(p):
        k = (len(v) - 1) * p
        f = int(k)
        return v[f] + (v[min(f + 1, len(v) - 1)] - v[f]) * (k - f)
    return f"{q(0.5):g} [{q(0.25):g}–{q(0.75):g}] (n={len(v)})"


def export(results, profile, path, include_text=True, run_info: dict | None = None, *, removed=None, flow=None,
           deid=False, stable_pct=None, followup=True, problems=None, pseudonymize=False):
    """removed: duplicate reports left out [(source, meta, status, kept source)]. flow: counts before analysis
    (rows read, empty, filtered). deid: de-identify report text and sentences in this workbook."""
    from .followup import (STABLE_PCT_DEFAULT, class_paths, finding_followup, measurement_followup, timeline)
    stable_pct = STABLE_PCT_DEFAULT if stable_pct is None else stable_pct
    """Results workbook, written as a STREAM (openpyxl write-only mode): rows go to disk as they are made.
    The earlier in-memory workbook needed ~3.4 GB for 50,000 reports and crashed the app on big sheets."""
    wb = Workbook(write_only=True)
    run_info = dict(run_info or {})
    if pseudonymize:
        from .deid import pseudonymize_results
        results, removed, key_rows = pseudonymize_results(results, removed)
        kp = Path(path).with_name(Path(path).stem + " - linkage key (keep separate).xlsx")
        kw = Workbook(write_only=True)
        _dict_sheet(kw, "Linkage key", key_rows, {"Original value": 24})
        kw.save(kp)
        run_info["Linkage key file"] = kp.name + " (not inside this workbook; store it apart)"
    from .deid import privacy_check
    for k, v in privacy_check(results, include_text=include_text, deid=deid, pseudonymized=pseudonymize,
                              kept_columns=[c for c in str(run_info.get("Columns kept", "")).split(", ")
                                            if c and c != "none"]):
        run_info["Privacy: " + k] = v
    shown = results
    if deid:
        from .deid import deidentify_result
        shown = [deidentify_result(r) for r in results]
    counts = Counter(r.classification for r in results)
    n = max(len(results), 1)
    from .eligibility import DEFAULT_POLICY, POLICY_TEXT, exclusions
    from .followup import undated_in_followup
    policy = run_info.get("Duplicate policy (research analyses)", DEFAULT_POLICY)
    policy = policy if policy in POLICY_TEXT else DEFAULT_POLICY
    run_info["Duplicate policy (research analyses)"] = f"{policy}: {POLICY_TEXT[policy]}"
    excl = exclusions(results, policy, when=datetime.now().strftime("%Y-%m-%d %H:%M"))
    undated = undated_in_followup(results, policy)
    rows = patient_rollup(results, policy)
    pc = Counter(d["Patient classification"] for d in rows)
    cc = Counter(k for r in results for k, v in r.found.items() if v > 0)

    # ---------------- Summary ----------------
    sm = wb.create_sheet("Summary")
    for col, w in (("A", 30), ("B", 14), ("C", 12), ("E", 18), ("F", 10)):
        sm.column_dimensions[col].width = w
    title = WriteOnlyCell(sm, value=f"Accio v{__version__} — {_clean(profile.name)}")
    title.font = Font(bold=True, size=16, color=NAVY)
    sm.append([title])
    sm.append([f"Generated {datetime.now():%Y-%m-%d %H:%M} · {len(results)} reports"])
    sm.append([])
    sm.append(_wcells(sm, ["Classification", "Reports", "%"], fill=HEAD_FILL, font=HEAD_FONT))
    for k in ("Likely", "Possible", "Unlikely"):
        a, b, c = _wcells(sm, [k, counts.get(k, 0), counts.get(k, 0) / n])
        a.fill = FILLS[k]
        c.number_format = "0.0%"
        sm.append([a, b, c])
    sm.append([])
    sm.append([])
    sm.append(_wcells(sm, ["Concept", "Reports with it"], fill=HEAD_FILL, font=HEAD_FONT))
    for c in profile.concepts:
        sm.append(_wcells(sm, [c.name, cc.get(c.name, 0)]))
    sm.append([])
    pat = _wcells(sm, ["", "", "", "", "Patients"])
    pat[4].font = Font(bold=True)
    sm.append(pat)
    for k in ("Likely", "Possible", "Unlikely"):
        row = _wcells(sm, ["", "", "", "", k, pc.get(k, 0)])
        row[4].fill = FILLS[k]
        sm.append(row)
    sm.append(_wcells(sm, ["", "", "", "", "Unique patients", len(rows)]))
    chart = BarChart()
    chart.title = "Classification"
    chart.add_data(Reference(sm, min_col=2, min_row=4, max_row=7), titles_from_data=True)
    chart.set_categories(Reference(sm, min_col=1, min_row=5, max_row=7))
    chart.legend = None
    chart.height, chart.width = 7, 12
    sm.add_chart(chart, "H4")

    paths = class_paths(results, policy=policy)
    for d in rows:
        d["Class over time"] = paths.get(d["MRN"], "")
    mrows = measurement_followup(results, profile, stable_pct, policy=policy) if followup else []
    frows = finding_followup(results, profile, policy=policy) if followup else []
    trows = timeline(results, profile, policy=policy) if followup else []
    by_mrn = {}
    for d in mrows:
        by_mrn.setdefault(d["MRN"], []).append((d.get("Location") or d["Measurement"])
                                                + f": {d['Trend'].lower()} "
                                                f"{d['First value']:g}→{d['Last value']:g}")
    for d in rows:
        d["Measurements over time"] = "; ".join(by_mrn.get(d["MRN"], []))

    # ---------------- Study summary (flow, Table 1, methods) ----------------
    _study_summary(wb, results, profile, rows, mrows, frows, removed or [], flow or {}, deid, stable_pct, policy=policy)

    # ---------------- Patients ----------------
    pt = wb.create_sheet("Patients")
    keys = list(rows[0].keys()) if rows else ["MRN"]
    _wheader(pt, keys, [16, 9, 13, 14, 20, 10, 16, 20, 24, 30, 50], len(rows))
    ci = keys.index("Patient classification") + 1 if "Patient classification" in keys else 0
    for d in rows:
        pt.append(_wcells(pt, [d[k] for k in keys],
                          fill=lambda i, d=d: FILLS[d["Patient classification"]] if i == ci else None))

    # ---------------- Follow-up over time ----------------
    if followup and (mrows or getattr(profile, "measurements", [])):
        _dict_sheet(wb, "Follow-up", mrows, {"MRN": 16, "Measurement": 26, "Values in date order": 60, "Location": 18,
                                              "Note": 32, "New after first report": 12,
                                              "First date": 13, "Last date": 13}, "Trend",
                    "No measurement was found in any report.")
    if followup and frows:
        _dict_sheet(wb, "Follow-up findings", frows, {"MRN": 16, "Concept": 26, "Path": 30,
                                                       "Change words used": 40}, "Status")
    if followup and trows:
        _dict_sheet(wb, "Timeline", trows, {"MRN": 16, "Report date": 13, "Source": 26, "Change words": 50,
                                            "Exam": 22}, "Classification")

    # ---------------- Results ----------------
    ws = wb.create_sheet("Results")
    meta_keys = [k for k in ("MRN", "Accession", "Report date", "Exam") if any(k in r.meta for r in results)]
    first = meta_keys or ["Report ID"]
    carried = list(dict.fromkeys(k for r in results for k in r.meta if k not in meta_keys))
    measures = []
    for m in getattr(profile, "measurements", []):
        measures.append(m.name)
        if getattr(m, "loc_res", None):
            measures.append(f"{m.name} by location")
    others = list(dict.fromkeys(k for r in results for k in getattr(r, "others", {})))
    other_cols = [c for o in others for c in (f"{o}: class", f"{o}: score")]
    cols = first + ["Source", "Classification", "Score", "Requirement met",
                    "Concepts found", "Key evidence", "Negated mentions", "Change over time"] + measures + carried \
        + other_cols
    widths = [16] * len(first) + [24, 14, 8, 12, 40, 70, 40, 22] + [14] * len(measures) + [18] * len(carried) \
        + [16, 9] * len(others)
    cls_col = len(first) + 2
    if include_text:
        cols.append("Report (highlighted)")
        widths.append(90)
    _wheader(ws, cols, widths, len(results))
    for r in shown:
        affirmed = [h for h in r.hits if not h.negated]
        evidence = " | ".join(dict.fromkeys(
            f"[{h.concept}] {h.sentence}" + (f" ({h.status})" if h.status != "affirmed" else "")
            for h in affirmed))
        negated = " | ".join(dict.fromkeys(f"{h.concept}: {h.term}" for h in r.hits if h.negated))
        concepts = ", ".join(f"{k} ({v:+g})" for k, v in sorted(r.found.items(), key=lambda kv: -kv[1]))
        ids = [r.meta.get(k, "") for k in meta_keys] if meta_keys else [r.report_id]
        changes = ", ".join(dict.fromkeys(f"{h.concept}: {h.change}" for h in r.hits if h.change and not h.negated))
        row = ids + [r.source, r.classification, r.score, "Yes" if r.requirement_met else "No", concepts,
                     evidence, negated, changes]
        row += [_measure_cell(r, k) for k in measures] + [r.meta.get(k, "") for k in carried]
        for o in others:
            od = getattr(r, "others", {}).get(o, {})
            row += [od.get("class", ""), od.get("score", "")]
        if include_text:
            row.append(_highlighted(r.text, r.hits))
        ws.append(_wcells(ws, row, fill=lambda i, r=r: FILLS.get(r.classification) if i == cls_col else None,
                          wrap_from=cls_col + 3, top=True))

    # ---------------- Evidence ----------------
    ev = wb.create_sheet("Evidence")
    _wheader(ev, ["MRN / Report ID", "Accession", "Concept", "Matched text", "Status", "Change", "Section",
                  "Points", "Sentence"], [16, 16, 22, 24, 18, 11, 12, 8, 100], sum(len(r.hits) for r in shown))
    for r in shown:
        for h in r.hits:
            ev.append(_wcells(ev, [r.meta.get("MRN", r.report_id), r.meta.get("Accession", ""), h.concept, h.term,
                                   h.status, h.change, h.section, h.contribution, h.sentence]))

    # ---------------- Measurement evidence ----------------
    if getattr(profile, "measurements", None):
        _dict_sheet(wb, "Measurement evidence", [
            {"MRN / Report ID": r.meta.get("MRN", r.report_id), "Accession": r.meta.get("Accession", ""),
             "Report date": r.meta.get("Report date", ""), **e}
            for r in shown for e in r.measure_evidence],
            {"Sentence": 100, "Location": 22, "Location from": 18, "Measurement": 20},
            empty_note="No measurement values were found.")

    # ---------------- Reports left out of research analyses (still in Results) ----------------
    if excl or undated:
        _dict_sheet(wb, "Exclusions", excl + [
            {"Report": r.source or r.report_id, "MRN": r.meta.get("MRN", ""), "Accession": r.meta.get("Accession", ""),
             "Report date": r.meta.get("Report date (as written)", r.meta.get("Report date", "")),
             "Status": "follow-up only", "Reason": why, "Policy": policy,
             "Classification (shown in Results)": r.classification} for r, why in undated],
            {"Report": 26, "Reason": 50, "Representative report": 22})

    # ---------------- Duplicates left out ----------------
    if removed:
        _dict_sheet(wb, "Duplicates removed", [
            {"Removed report": src, "MRN": m.get("MRN", ""), "Accession": m.get("Accession", ""),
             "Report date": m.get("Report date", ""), "Why": why, "Kept report": kept}
            for src, m, why, kept in removed], {"Removed report": 26, "Kept report": 26, "Why": 40})

    # ---------------- Documents that could not be analysed ----------------
    if problems:
        _dict_sheet(wb, "Not analysed", list(problems), {"File": 40, "Status": 42, "Detail": 50})

    # ---------------- Several profiles ----------------
    if others:
        cmp_rows = []
        for o in others:
            for k in ("Likely", "Possible", "Unlikely"):
                d = {"Profile": o, "Class": k,
                     "Reports": sum(getattr(r, "others", {}).get(o, {}).get("class") == k for r in results)}
                for k2 in ("Likely", "Possible", "Unlikely"):
                    d[f"…and {profile.name}: {k2}"] = sum(
                        getattr(r, "others", {}).get(o, {}).get("class") == k and r.classification == k2
                        for r in results)
                cmp_rows.append(d)
        _dict_sheet(wb, "Profiles compared", cmp_rows, {"Profile": 30}, "Class")

    # ---------------- Run info (provenance) ----------------
    ri = wb.create_sheet("Run info")
    info = {"Accio version": __version__, "Run date": f"{datetime.now():%Y-%m-%d %H:%M:%S}",
            "Profile": profile.name, "Profile SHA-256": sha256_profile(profile),
            "Reports analysed": len(results), "Unique patients": len(rows)}
    info.update(run_info or {})
    if others:
        info["Other profiles in this run"] = ", ".join(others)
    info["Follow-up: stable if change within"] = f"{stable_pct:g}% of the first value (or the measurement's " \
                                                 "minimum change, if larger)"
    info["Report text de-identified in this file"] = "yes" if deid else "no"
    from .engine import F_HISTORICAL, F_HISTORY_SECTION, F_PROBABLE, F_UNCERTAIN
    info.update({"Weight: uncertain": F_UNCERTAIN, "Weight: probable": F_PROBABLE,
                 "Weight: historical": F_HISTORICAL, "Weight: clinical-history section": F_HISTORY_SECTION,
                 "Weight: impression section": profile.impression_bonus})
    _wheader(ri, ["Item", "Value"], [30, 90], len(info))
    for k, v in info.items():
        ri.append(_wcells(ri, [k, str(v)]))

    # ---------------- Profile ----------------
    pf = wb.create_sheet("Profile used")
    pf.column_dimensions["A"].width = 120
    h = WriteOnlyCell(pf, value="The exact search profile used for this run (for reproducibility):")
    h.font = Font(bold=True)
    pf.append([h])
    mono = Font(name="Consolas")
    for line in json.dumps(profile.to_dict(), indent=2, ensure_ascii=False).splitlines():
        pf.append(_wcells(pf, [line], font=mono))

    wb.save(path)
    return path


def _fmt_ci(t, status=""):
    """Estimate with its 95 % CI; when the interval is not estimable (1.8.8 F4) the reason replaces it."""
    v, lo, hi = t
    if v != v:
        return "—" + (f" ({status})" if status else "")
    if status:
        return f"{v:.3f} (95 % CI {status[0].lower() + status[1:]})"
    return f"{v:.3f}" + ("" if lo != lo else f" (95 % CI {lo:.3f}–{hi:.3f})")


def _agreement_sheet(ws, ag):
    """Reviewer-agreement results (research.rater_agreement) with every denominator shown."""
    ws.column_dimensions["A"].width = 52
    for col in "BCDEFG":
        ws.column_dimensions[col].width = 16
    if "table" not in ag:                                   # older binary-only result
        for k, v in ag.items():
            if k not in ("disagreements",):
                _append(ws, [k, round(v, 3) if isinstance(v, float) and v == v else str(v)])
        return
    _append(ws, ["Review units compared", ag["units"]])
    _append(ws, ["Reviewer 1 (rows) × reviewer 2 (columns)", *ag["states"]])
    for c in ws[ws._current_row]:
        c.fill, c.font = HEAD_FILL, HEAD_FONT
    for a in ag["states"]:
        _append(ws, [a, *[ag["table"][a][b] for b in ag["states"]]])
    _append(ws, [])
    for k in ("Matched review units (both reviewers answered P/N/I)", "Positive-positive", "Negative-negative",
              "Positive-negative disagreements", "Positive-indeterminate disagreements",
              "Negative-indeterminate disagreements", "Indeterminate-indeterminate", "Missing labels (reviewer 1)",
              "Missing labels (reviewer 2)", "Invalid labels (reviewer 1)", "Invalid labels (reviewer 2)",
              "Unmatched review units (not answered by both)", "Labels for IDs outside the review units"):
        _append(ws, [k, ag[k]])
    _append(ws, [])
    _append(ws, ["3-category agreement (positive / negative / indeterminate)", f"n = {ag['3-category n']}"])
    _append(ws, ["  Raw agreement", _fmt_ci(ag["3-category raw agreement"])])
    st_ = ag.get("interval status", {})
    _append(ws, ["  Cohen's kappa (unweighted; bootstrap CI)", _fmt_ci(ag["3-category kappa"],
                                                                         st_.get("3-category kappa", ""))])
    _append(ws, ["Binary agreement (both said positive or negative)", f"n = {ag['binary n (both positive or negative)']}"])
    _append(ws, ["  Excluded: indeterminate (either reviewer)",
                 ag["excluded from binary kappa"]["indeterminate (either reviewer)"]])
    _append(ws, ["  Excluded: missing or invalid (either reviewer)",
                 ag["excluded from binary kappa"]["missing or invalid (either reviewer)"]])
    _append(ws, ["  Raw agreement", _fmt_ci(ag["binary raw agreement"])])
    _append(ws, ["  Cohen's kappa (bootstrap CI)", _fmt_ci(ag["binary kappa"], st_.get("binary kappa", ""))])
    for k in ("positive agreement", "negative agreement", "prevalence index", "bias index"):
        v = ag[k]
        _append(ws, ["  " + k[0].upper() + k[1:], "—" if v != v else round(v, 3)])
    for k, v in (ag.get("accio") or {}).items():
        _append(ws, [k, "—" if v != v else round(v, 3)])
    for n in ag["notes"]:
        _append(ws, ["Note", n])
    _append(ws, ["Method", "Units are matched by internal review ID only (verified key); missing is never "
                 "negative; indeterminate is a category of its own and is excluded only from the binary kappa, as "
                 "counted above. Wilson 95 % CI for proportions; kappa CI by bootstrap over units (1,000 "
                 "resamples, seed 2026), not given when kappa is undefined in more than 10 % of resamples."])


def export_adjudication(ag, path, shown_id, design_id="", notes1=None, notes2=None, overwrite=False):
    """Workbook listing every review unit that needs adjudication under the reference-standard rules (reference.py:
    reviewers disagree, one answer is missing or invalid; units NO reviewer answered stay unresolved and are not
    listed). IDs are the review codes the reviewers saw; no MRN, crosswalk, Accio class or score. Each row carries
    a random row check code; what was sent out is recorded in Accio's protected area (manifest) so the completed
    workbook can be verified on import (import_adjudication). Nothing is resolved automatically.
    1.8.8: written through a transaction (never half-written); reviewer notes are scanned for possible
    identifiers and the count is returned as .privacy_flags."""
    from .deid import privacy_scan
    from .reference import ADJ_COLS, ADJ_ID, adjudication_units, new_manifest, save_manifest
    from .transact import Transaction
    p = Path(path)
    if p.exists() and not overwrite:
        raise ReviewExportError(f"“{p.name}” already exists; it was not overwritten.")
    notes1, notes2 = notes1 or {}, notes2 or {}
    per = {k: (a, b) for k, a, b in ag["per_unit"]}
    units = adjudication_units(ag)
    shown = [shown_id(k) for k in units]
    m = new_manifest(design_id, shown, {shown_id(k): per[k][0] for k in units},
                     {shown_id(k): per[k][1] for k in units})
    wb = Workbook()
    ws = wb.active
    ws.title = "Adjudication"
    _header(ws, ADJ_COLS, [14, 14, 16, 16, 40, 40, 18, 20, 40, 14, 18])
    flags = 0
    for k, sid in zip(units, shown):
        a, b = per[k]
        n1, n2 = notes1.get(norm_review(sid), ""), notes2.get(norm_review(sid), "")
        flags += len(privacy_scan(str(n1 or ""))) + len(privacy_scan(str(n2 or "")))
        _append(ws, [sid, m["units"][norm_review(sid)]["token"], a, b, n1, n2, "pending", "", "", "", ""])
    ab = wb.create_sheet("About")
    for row in ([ADJ_ID, m[ADJ_ID]], ["Design ID", design_id], ["Units listed", len(units)],
                ["What is listed", "Every review unit where the reviewers' answers differ, or where one answer is "
                 "missing or invalid. Units that no reviewer answered stay unresolved and are not listed."],
                ["How to adjudicate", "Re-read the unit's reports in the reviewer workbook and decide using the "
                 "Protocol sheet. Do NOT take the majority, the later or the more senior answer automatically. "
                 "For each row set the status to 'adjudicated' (enter 1, 0 or I and the reason) or to 'not "
                 "adjudicated' (the unit stays unresolved). Do not edit the Review ID, row check or reviewer "
                 "columns; sort whole rows only."],
                ["Privacy", "Review codes only; the link to patients is in the key file, which is not included. "
                 f"Reviewer notes copied here were checked automatically: {flags} possible identifier(s) flagged. "
                 "Check the notes before sharing."]):
        _append(ab, row)
    try:
        tx = Transaction("adjudication export", {"adjudication": p})
    except OSError as e:
        raise ReviewExportError(f"Cannot prepare the export ({type(e).__name__}: {e}); nothing was written.") from e
    try:
        wb.save(tx.new_path("adjudication"))
        tx.generated()
        tx.set_state("validated")
        tx.preserve_originals(overwrite)
        tx.publish()
        save_manifest(m)
    except BaseException as e:
        problems = tx.rollback()
        if problems:
            raise ReviewExportIncomplete("The adjudication workbook export could not be undone: " + "; ".join(problems)
                                         + f". Recovery folder: “{tx.dir}”.") from e
        tx.discard()
        if isinstance(e, OSError):
            raise ReviewExportError(f"Writing the adjudication workbook failed ({type(e).__name__}: {e}); "
                                    "nothing was changed.") from e
        raise
    info = tx.finish()

    class _P(type(p)):
        pass
    out = _P(p)
    out.privacy_flags, out.adjudication_id, out.cleanup_error = flags, m[ADJ_ID], info["cleanup_error"]
    out.previous_dir = info["previous_dir"]
    return out


def norm_review(v):
    from .research import norm_id
    return norm_id(v)


def _pct(t, status=""):
    p, lo, hi = t
    if p != p:
        return "—" + (f" ({status})" if status else "")
    if status:                                 # 1.8.8 F4: the reason replaces a meaningless interval
        return f"{p:.1%}  (95 % CI {status[0].lower() + status[1:]})"
    return f"{p:.1%}  ({lo:.1%}–{hi:.1%})"


def export_validation(val, profile, path):
    wb = Workbook()
    wb_ref_table = val.get("reference_table")
    ws = wb.active
    ws.title = "Validation"
    ws.column_dimensions["A"].width = 26
    ws.column_dimensions["B"].width = 30
    ws.column_dimensions["C"].width = 30
    ws["A1"] = f"Accio v{__version__} — validation of “{profile.name}”"
    ws["A1"].font = Font(bold=True, size=15, color=NAVY)
    ws["A2"] = (f"{val['matched']} of {val['labels']} labelled reports matched by {val['key']}.  "
                "Proportions with Wilson 95 % confidence intervals.")
    _append(ws, [])
    ref = val.get("reference") or {"Reference standard": "Not recorded (labels of the reviewer loaded)"}
    for k, v in ref.items():                     # 1.8.8 F3: the report always names its reference standard
        _append(ws, [k, str(v)])
    for k, v in (val.get("profile provenance") or {}).items():   # 1.8.8 F9
        _append(ws, [k, str(v)])
    _append(ws, [])
    _append(ws, ["Metric", "Likely = positive", "Likely or Possible = positive"])
    for c in ws[ws._current_row]:
        c.fill, c.font = HEAD_FILL, HEAD_FONT
    st, le = val["strict"], val["lenient"]
    for k in ("Sensitivity", "Specificity", "PPV", "NPV", "Accuracy"):
        _append(ws, [k, _pct(st[k]), _pct(le[k])])
    for k in ("F1", "Kappa"):
        _append(ws, [k if k == "F1" else "Cohen's kappa", f"{st[k]:.3f}", f"{le[k]:.3f}"])
    for k in ("TP", "FP", "FN", "TN", "N"):
        _append(ws, [k, st[k], le[k]])

    _append(ws, [])
    if val.get("strict_w"):
        sw, lw = val["strict_w"], val["lenient_w"]
        _append(ws, ["Corrected for sampling", "Likely = positive", "Likely or Possible = positive"])
        for c in ws[ws._current_row]:
            c.fill, c.font = HEAD_FILL, HEAD_FONT
        ss, ls = val.get("strict_w_status", {}), val.get("lenient_w_status", {})
        for k in ("Sensitivity", "Specificity", "PPV", "NPV", "Accuracy"):
            _append(ws, [k, _pct(sw[k], ss.get(k, "")), _pct(lw[k], ls.get(k, ""))])
        for k in ("F1", "Kappa"):
            _append(ws, [k if k == "F1" else "Cohen's kappa", f"{sw[k]:.3f}", f"{lw[k]:.3f}"])
        for k in ("TP", "FP", "FN", "TN", "N"):
            _append(ws, [f"{k} (estimated in cohort)", round(sw[k]), round(lw[k])])
        _append(ws, [])
        unit = val.get("weight unit", "unit")
        _append(ws, ["Methods", f"Weighting method: {val.get('method', '')}. Unit: {unit}. "
                     f"{val.get('assumption', '')} Each labelled {unit} was weighted by (eligible {unit}s in its "
                     "Accio class) / (" + ("sampled" if val.get("method", "").startswith("design") else "labelled")
                     + f" {unit}s in that class); 95 % confidence intervals by stratified bootstrap (1,000 "
                     "resamples, seed 2026)."])
        for name in ("bounds missing all negative", "bounds missing all positive"):
            if name in val:
                b_ = val[name]
                _append(ws, [f"Sensitivity analysis: {name[7:]}", f"Likely: sensitivity {b_['strict']['Sensitivity']:.1%}",
                             f"Likely+Possible: sensitivity {b_['lenient']['Sensitivity']:.1%}"])
    elif val.get("weighted_note"):
        _append(ws, ["Corrected for sampling", val["weighted_note"]])
    _append(ws, [])
    if val.get("label counts"):
        _append(ws, ["Reference labels", "Count"])
        for c in ws[ws._current_row]:
            c.fill, c.font = HEAD_FILL, HEAD_FONT
        for k_, v_ in val["label counts"].items():
            _append(ws, [k_, v_])
        _append(ws, ["", val.get("label counts note", "")])
        _append(ws, [])
    _append(ws, ["Weighting performed", "yes" if val.get("weighted") else "no"])
    for label_, k_ in (("Eligible reports", "eligible reports"), ("Eligible patient units", "eligible patient units"),
                       ("Unmatched labels", "unmatched labels")):
        if k_ in val:
            _append(ws, [label_, val[k_]])
    if val.get("sampled"):
        ind = val.get("indeterminate") or {}
        _append(ws, ["Accio class (stratum)", "Eligible units", "Sampled units", "Labelled 1/0",
                     "Sampled without a 1/0 label", "of which indeterminate", "Weight"])
        for c in ws[ws._current_row]:
            c.fill, c.font = HEAD_FILL, HEAD_FONT
        for c in ("Likely", "Possible", "Unlikely"):
            _append(ws, [c, val["cohort"][c], val["sampled"][c], val["labelled"][c], val["missing"][c],
                         ind.get(c, "not known") if ind else "not known",
                         round(val["weights"][c], 4) if val.get("weights") else "not weighted"])
    if val.get("unit"):
        _append(ws, [])
        _append(ws, ["Unit of analysis", val["unit"]])
        _append(ws, ["Sampling design (as declared)", val.get("design", "Unknown")])
        _append(ws, ["Duplicate policy", val.get("policy", "")])
        prov = val.get("provenance") or {}
        if prov:
            _append(ws, ["Provenance verified", "yes" if prov.get("verified") else "no"])
            for r_ in prov.get("reasons", []):
                _append(ws, ["Not verified because", r_])
            for k_, v_ in (prov.get("info") or {}).items():
                _append(ws, [k_, v_])
    for w in val.get("warnings", []):
        _append(ws, ["Warning", w])

    cv = wb.create_sheet("Score cut-offs")
    _header(cv, list(val["curve"][0].keys()) if val["curve"] else ["Score ≥"], [10, 13, 13, 10, 7, 7, 7, 7])
    for d in val["curve"]:
        _append(cv, [round(v, 4) if isinstance(v, float) else v for v in d.values()])

    if val.get("inter_rater"):
        _agreement_sheet(wb.create_sheet("Inter-rater"), val["inter_rater"])
    if wb_ref_table:                             # 1.8.8 F3: source of every final label, originals kept
        rs = wb.create_sheet("Reference standard")
        _header(rs, ["Review unit", "Reviewer 1", "Reviewer 2", "Final label", "Source", "Adjudication reason",
                     "Date", "Adjudicator"], [24, 11, 11, 11, 40, 50, 12, 16])
        for r in wb_ref_table:
            _append(rs, [r["unit"], r["Reviewer 1"], r["Reviewer 2"], r["final"] or "unresolved", r["source"],
                         r["reason"], r["date"], r["adjudicator"]])

    er = wb.create_sheet("Disagreements")
    _header(er, ["MRN", "Accession", "Reference", "Accio", "Score", "Concepts found", "Key evidence", "Report"],
            [16, 16, 11, 11, 8, 40, 70, 90])
    for r, t in val["errors"]:
        ev = " | ".join(dict.fromkeys(f"[{h.concept}] {h.sentence} ({h.status})" for h in r.hits if not h.negated))
        _append(er, [r.meta.get("MRN", r.report_id), r.meta.get("Accession", ""), "Positive" if t else "Negative",
                   r.classification, r.score, ", ".join(r.found), ev[:MAX_CELL], r.text[:MAX_CELL]])
        for c in er[er._current_row]:
            c.alignment = Alignment(vertical="top", wrap_text=True)
    wb.save(path)
    return path


PATIENT_LABEL_COL = "Patient-level reference label (1 = positive, 0 = negative, I = indeterminate)"
REPORT_LABEL_COL = "Reviewer label (1 = positive, 0 = negative, I = indeterminate)"
ANNOTATION_COL = "Report annotation (optional; NOT used as the patient label)"


class ReviewExportError(ValueError):
    """A review workbook that would misrepresent the sample is refused rather than written."""


def review_protocol(profile=None, policy="", period=("", ""), unit="patient"):
    """The adjudication protocol given to the reviewer (rows of [topic, text])."""
    from .eligibility import POLICY_TEXT
    target = getattr(profile, "name", "") or "the finding defined by the study protocol"
    desc = getattr(profile, "description", "")
    rows = [
        ["What you are labelling",
         "A PATIENT-LEVEL CONCLUSION FROM THE REPORTS SHOWN: whether the reports of this patient, read together, "
         "document the target condition. It is a report-derived reference label. It is NOT an independent "
         "clinical or imaging diagnosis: you are not re-reading images or the clinical record, and the label "
         "cannot be better than what the reports say."
         if unit == "patient" else
         "A REPORT-LEVEL FINDING: whether this one report documents the target condition. It says nothing about "
         "the patient's other reports or the true diagnosis."],
        ["Target condition", target + (f" — {desc}" if desc else "")],
        ["Positive (1)", "At least one report shown documents the target condition as present in this patient "
         "(stated as present, probable or consistent with), and no later report shown states that it was wrong "
         "(e.g. 'previously reported … not confirmed', 'artefact', 'corrected report')."],
        ["Negative (0)", "The reports shown, read together, do not document the target condition, or document "
         "it only as absent / excluded."],
        ["Indeterminate (I)", "The reports are insufficient or contradictory and you cannot decide (e.g. only "
         "'cannot exclude' or 'possible' wording, or reports contradict without resolution). Indeterminate is "
         "never counted as negative: the patient is reported as having no usable label and cohort-weighted "
         "estimates are withheld."],
        ["Earlier positive, later negative", "A finding documented as present and later described as resolved, "
         "treated or no longer visible is still POSITIVE (the patient had it). Only a later report that says the "
         "earlier finding was NOT present (misread, artefact, corrected) makes it negative."],
        ["Conflicting reports", "Use the most specific and most recent statement about whether the finding "
         "existed; if they cannot be reconciled, use Indeterminate and explain in the notes."],
        ["Documented vs confirmed", "Documented in a report is enough for Positive. Confirmation by pathology, "
         "follow-up or another test is NOT required and is NOT checked; note it if a report mentions it."],
        ["Reports shown", "Every report of the patient that Accio analysed and that is eligible under the "
         f"duplicate policy ({policy}: {POLICY_TEXT.get(policy, '')})"
         + (f", dated {period[0]} to {period[1]}" if period[0] else "")
         + ". Reports outside this data set (other systems, other dates, duplicates left out) are not shown."],
        ["Report annotations", "Optional per-report notes on the Reports sheet. They are never used as the "
         "patient-level label."],
        ["Blinding", "This workbook contains no Accio result. Do not open the separate key file."],
    ]
    return rows


def key_path_for(path, key_dir=None):
    """Default location of the key file for a reviewer workbook (1.8.8, Q3): a separate keys folder
    (Documents/Accio/keys unless the user chose another), never beside the workbook by default."""
    from .transact import KEY_SUFFIX, default_keys_dir
    return Path(key_dir or default_keys_dir()) / (Path(path).stem + KEY_SUFFIX)


class ReviewExportLocked(ReviewExportError):
    """A destination file could not be replaced because it is open or locked (1.8.8 F11); nothing was changed."""


def _locked(e, name):
    return ReviewExportLocked(f"“{name}” is open in another program (for example Excel) or locked, so it could not "
                              "be replaced. Nothing was changed. Close the file and try again.")


class ExportResult(tuple):
    """(workbook path, key path) plus what happened: transaction id, where replaced files were kept, and any
    clean-up problem that the user must be told about."""
    txid = None
    previous_dir = None
    cleanup_error = None


class ReviewExportIncomplete(ReviewExportError):
    """Publishing failed AND could not be fully rolled back; the message lists what is on disk and what to do."""


def export_review(sample, path, design=None, results=None, policy=None, *, profile=None, pseudonymous=True,
                  deid=True, overwrite=False, key_path=None, reviewers=None, privacy_review=None):
    """Blinded review workbook plus a separate key file. Nothing from Accio's answer is written to the workbook.

    Patient-level samples (1.8.4) list EVERY eligible report of each sampled patient and take one patient-level
    label. Since 1.8.5 this fails closed: it requires the sampling design, all analysed results and the policy,
    checks that the design's unit, policy and cohort fingerprint match them and that every sampled patient is
    in that cohort, and raises ReviewExportError otherwise (never a single-report "patient" workbook).
    Report-level samples (design unit "report") need only the sample.

    pseudonymous (default): the reviewer sees review codes (RV-0001, RV-0001-02) instead of MRN, accession,
    file names or row numbers; the link to the real identifiers is the Crosswalk sheet of the key file. Report
    text and dates are still shown (clinically necessary); deid=True applies Accio's rule-based text
    de-identification to the report text (it cannot catch everything)."""
    from .dates import date_key
    from .eligibility import POLICY_TEXT, eligible
    import copy
    from .research import (COPY_ID, DESIGN_DIGEST, MAPPING_DIGEST, REVIEWER, ROW_CHECK, ROW_CHECK_COL, ROW_INTEGRITY,
                           ROW_INTEGRITY_VERSION, cohort_fingerprint, design_digest, mapping_digest, new_row_tokens,
                           patient_key, review_id)
    if not design:
        raise ReviewExportError("A review workbook needs the sampling design (sampling_design()).")
    names = reviewer_names(reviewers)
    dests = reviewer_paths(path, names)
    dest_key = Path(key_path) if key_path else key_path_for(path)
    if dest_key.resolve() in {d.resolve() for d in dests}:
        raise ReviewExportError("The key file and the reviewer workbook cannot be the same file.")
    existing = [x for x in (*dests, dest_key) if x.exists()]
    if existing and not overwrite:
        raise ReviewExportError("Not overwritten without permission: " + ", ".join(f"“{x.name}”" for x in existing)
                                + " already exist(s). Choose another name, or allow replacing both files.")
    design = copy.deepcopy(design)                 # never change the caller's design object
    unit = design.get("Unit")
    if unit not in ("patient", "report"):
        raise ReviewExportError(f"Unknown sampling unit in the design: {unit!r}.")
    if not design.get("Design ID"):
        raise ReviewExportError("The sampling design has no Design ID.")
    if design.get(DESIGN_DIGEST) != design_digest(design):
        raise ReviewExportError("The sampling design was changed after the sample was drawn (design digest "
                                "differs), or it was not made by sampling_design(). Draw a new review sample.")
    # the sample must be exactly the design's sampled units, each once (canonical internal review IDs)
    ids = [review_id(r, unit) for r in sample]
    seen_obj = set()
    for r in sample:
        if id(r) in seen_obj:
            raise ReviewExportError("The same report appears more than once in the sample.")
        seen_obj.add(id(r))
    dup = sorted({x for x in ids if ids.count(x) > 1})
    if dup:
        raise ReviewExportError(f"{len(dup)} {unit}(s) appear more than once in the sample; each sampled {unit} "
                                "must appear exactly once.")
    expected = list(design.get("sampled", []))
    if sorted(ids) != sorted(expected):
        extra, missing = set(ids) - set(expected), set(expected) - set(ids)
        raise ReviewExportError(f"The sample does not match the design {design['Design ID']}: {len(missing)} "
                                f"sampled {unit}(s) missing, {len(extra)} not in the design. Export the sample "
                                "that was drawn with this design.")
    if unit == "report":
        policy = policy or design.get("Policy")    # report-level: one report per row, nothing is grouped
    grouped = None
    if unit == "patient":
        if results is None:
            raise ReviewExportError("A patient-level review needs all analysed results, so that every eligible "
                                    "report of each sampled patient can be shown.")
        if not policy or policy not in POLICY_TEXT:
            raise ReviewExportError("A patient-level review needs the duplicate policy of the analysis "
                                    "(it decides which of each patient's reports are shown).")
        if design.get("Policy") != policy:
            raise ReviewExportError(f"The sample was drawn under policy {design.get('Policy')!r}, "
                                    f"not {policy!r}.")
        if design.get("Cohort fingerprint") != cohort_fingerprint(results, unit, policy):
            raise ReviewExportError("The results supplied are not the cohort the sample was drawn from "
                                    "(cohort fingerprint differs).")
        pool = eligible(results, policy)
        pool_ids = {id(r) for r in pool}
        stray = [r for r in sample if id(r) not in pool_ids]
        if stray:
            raise ReviewExportError(f"{len(stray)} sampled reports are not eligible reports of the supplied "
                                    "cohort under this policy.")
        grouped = {}
        for r in pool:
            grouped.setdefault(patient_key(r), []).append(r)
        for k in grouped:
            grouped[k].sort(key=lambda r: (date_key(r.meta.get("Report date", "")) == "",
                                           date_key(r.meta.get("Report date", "")), r.source or r.report_id))
    from .deid import deidentify_for_review
    base_text = (lambda r: deidentify_for_review(r.text, r)) if deid else (lambda r: r.text)
    exam_of = (lambda r: deidentify_for_review(str(r.meta.get("Exam", "") or ""), r)) if deid else \
        (lambda r: r.meta.get("Exam", ""))
    # 1.8.8 F7 (Q6): every passage the automated check flags must have the user's decision before export
    items = review_privacy_items(sample, results, policy, unit, deid)
    decided = check_privacy_review(items, privacy_review)
    edits = {}
    for it in items:
        d = decided[it["key"]]
        rep = {"redact": "[REDACTED]", "edit": d.get("text", ""), "keep": it["passage"]}[d["action"]]
        edits.setdefault(it["report"], []).append((it["start"], it["end"], rep))

    def text_of(r):
        t = base_text(r)
        for a, b, rep in sorted(edits.get(review_id(r, "report"), []), reverse=True):
            t = t[:a] + rep + t[b:]
        return t
    privacy_rows = []                         # one row per flagged passage, with the decision: key file only
    by_report = {}
    for it in items:
        by_report.setdefault(it["report"], []).append(it)

    def scan(code, r):
        for it in by_report.get(review_id(r, "report"), []):
            d = decided[it["key"]]
            privacy_rows.append((code, it["category"], it["context"], d["action"],
                                 d.get("text", "") if d["action"] == "edit" else "", d.get("reason", "")))

    # identifiers the reviewer sees
    def rcode(i):
        return f"RV-{i:04d}" if pseudonymous else None
    crosswalk = []
    # 1.8.8: one workbook per named reviewer (F2), each with its own copy ID and its own random row check code per
    # review row (F1). The key records every copy; the same copy can therefore never be counted as two reviewers.
    import uuid
    copies = [(uuid.uuid4().hex[:12].upper(), name, new_row_tokens(len(sample))) for name in names]
    tokens = copies[0][2]
    shown_ids = []
    design[ROW_INTEGRITY] = ROW_INTEGRITY_VERSION
    wb = Workbook()
    ws = wb.active
    if grouped is not None:
        ws.title = "Patient labels"
        cols = ["Review #", "Review ID"] + ([] if pseudonymous else ["MRN"]) + [
            "Reports to review", "First valid report date", "Last valid report date", "Reports without a valid date",
            PATIENT_LABEL_COL, "Reviewer notes", ROW_CHECK_COL]
        _header(ws, cols, [9, 26] + ([] if pseudonymous else [16]) + [10, 14, 14, 12, 26, 50, 16])
        rs_rows = []
        for i, r in enumerate(sample, 1):
            reps = grouped[patient_key(r)]
            keys = [date_key(x.meta.get("Report date", "")) for x in reps]
            valid = sorted(k[:10] for k in keys if k)
            shown_id = rcode(i) or review_id(r, unit)
            tok = tokens[i - 1]
            shown_ids.append(shown_id)
            crosswalk.append({"Review ID shown": shown_id, "Review ID": review_id(r, unit),
                              "MRN": r.meta.get("MRN", ""), "Report ID shown": "", "Report": ""})
            _append(ws, [i, shown_id] + ([] if pseudonymous else [r.meta.get("MRN", "")]) + [
                len(reps), valid[0] if valid else "", valid[-1] if valid else "", sum(1 for k in keys if not k),
                "", "", tok])
            for j, x in enumerate(reps, 1):
                rep_id = f"{shown_id}-{j:02d}" if pseudonymous else review_id(x, "report")
                crosswalk.append({"Review ID shown": shown_id, "Review ID": review_id(r, unit),
                                  "MRN": x.meta.get("MRN", ""), "Report ID shown": rep_id,
                                  "Report": review_id(x, "report"), "Accession": x.meta.get("Accession", "")})
                k = date_key(x.meta.get("Report date", ""))
                rs_rows.append([i, shown_id, f"{j} of {len(reps)}", rep_id,
                                k[:10] if k else "", x.meta.get("Date status", "") if not k else "",
                                *([] if pseudonymous else [x.meta.get("Accession", "")]),
                                exam_of(x), text_of(x)[:MAX_CELL], ""])
                scan(rep_id, x)
        rs = wb.create_sheet("Reports")
        _header(rs, ["Review #", "Review ID", "Report", "Report ID", "Report date (valid)", "Date problem",
                     *([] if pseudonymous else ["Accession"]), "Exam", "Report text", ANNOTATION_COL],
                [9, 14, 8, 16, 13, 20] + ([] if pseudonymous else [16]) + [18, 100, 22])
        for row in rs_rows:
            _append(rs, row)
            for c in rs[rs._current_row]:
                c.alignment = Alignment(vertical="top", wrap_text=True)
    else:
        ws.title = "Review"
        _header(ws, ["Review #", "Review ID"] + ([] if pseudonymous else ["MRN", "Accession"]) + [
            "Report date", "Report text", REPORT_LABEL_COL, "Reviewer notes", ROW_CHECK_COL],
            [9, 24] + ([] if pseudonymous else [16, 16]) + [13, 100, 20, 40, 16])
        for i, r in enumerate(sample, 1):
            shown_id = rcode(i) or review_id(r, unit)
            tok = tokens[i - 1]
            shown_ids.append(shown_id)
            crosswalk.append({"Review ID shown": shown_id, "Review ID": review_id(r, unit),
                              "MRN": r.meta.get("MRN", ""), "Report ID shown": shown_id,
                              "Report": review_id(r, "report"), "Accession": r.meta.get("Accession", "")})
            k = date_key(r.meta.get("Report date", ""))
            _append(ws, [i, shown_id] + ([] if pseudonymous else [r.meta.get("MRN", ""), r.meta.get("Accession", "")])
                    + [k[:10] if k else "", text_of(r)[:MAX_CELL], "", "", tok])
            scan(shown_id, r)
            for c in ws[ws._current_row]:
                c.alignment = Alignment(vertical="top", wrap_text=True)
    period = ("", "")
    if grouped is not None:
        ks = sorted(k[:10] for rs_ in grouped.values() for x in rs_ for k in [date_key(x.meta.get("Report date", ""))]
                    if k)
        period = (ks[0], ks[-1]) if ks else ("", "")
    design["Review format"] = ("longitudinal: all eligible reports of each sampled patient, one patient-level label"
                               if grouped is not None else "one report per sampled report")
    design["Reviewer identifiers"] = ("pseudonymous review codes (crosswalk in key file)" if pseudonymous
                                      else "MRN / source shown to reviewer")
    design["Report text"] = ("rule-based redaction (names/IDs/contacts/addresses/dates of birth; report dates "
                             "kept)" if deid else "as written (no redaction)")
    n_act = {a: sum(1 for r in privacy_rows if r[3] == a) for a in ("redact", "edit", "keep")}
    design["Privacy flags"] = (f"{len(privacy_rows)} passage(s) flagged by the automated check, each reviewed before "
                               f"export: {n_act['redact']} redacted, {n_act['edit']} edited, {n_act['keep']} kept "
                               "with a reason (key file, 'Privacy review')")
    pr = wb.create_sheet("Protocol")
    _header(pr, ["Topic", "Instruction"], [30, 120])
    for row in review_protocol(profile, policy or design.get("Policy", ""), period, unit):
        _append(pr, row)
        for c in pr[pr._current_row]:
            c.alignment = Alignment(vertical="top", wrap_text=True)
    copy_rows = [{COPY_ID: cid, "Copy #": n, REVIEWER: name, "Review ID shown": sid, ROW_CHECK: t}
                 for n, (cid, name, toks) in enumerate(copies, 1) for sid, t in zip(shown_ids, toks)]
    design["Reviewer copies"] = "; ".join(f"{cid} = {name}" for cid, name, _t in copies)
    design[MAPPING_DIGEST] = mapping_digest(design["Design ID"], design.get("Cohort fingerprint"), unit, crosswalk,
                                            copy_rows)
    ab = wb.create_sheet("About")
    _append(ab, ["Design ID", design["Design ID"]])
    _append(ab, [MAPPING_DIGEST, design[MAPPING_DIGEST]])
    _append(ab, [COPY_ID, copies[0][0]])
    _append(ab, [REVIEWER, copies[0][1]])
    _append(ab, ["Match labels on", "Review ID + row check"])
    _append(ab, [ROW_INTEGRITY, ROW_INTEGRITY_VERSION])
    _append(ab, ["Privacy", ("Automated rule-based redaction was applied to the report text. " if deid else
                             "Report text is shown AS WRITTEN (no redaction). ")
                 + "Report dates and dates in the text are shown (not shifted). Automated checks cannot find every "
                   "identifier: this workbook is pseudonymised, NOT certified de-identified. Do not share it outside "
                   "the approved team without a privacy review."])
    _append(ab, ["How to label", "Follow the Protocol sheet. " + (
        "Read every report of the patient on the Reports sheet, then give ONE label per patient on the Patient "
        "labels sheet (1, 0 or I)." if grouped is not None else "Give one label per report (1, 0 or I).")
        + " Do not change Review IDs or the row check codes. You may sort WHOLE rows; never sort or move single columns."])
    # Accio's answers and the identity crosswalk go to a SEPARATE file: a hidden sheet in the reviewer's
    # workbook can be un-hidden with one right-click, which would unblind the reviewer.
    kb = Workbook()
    key = kb.active
    key.title = "Accio key"
    _header(key, ["Review #", "Review ID shown", "Review ID", "MRN", "Accession", "Accio classification", "Score",
                  "Accio's highest-ranked report (stratum)", "Reports shown to reviewer"],
            [9, 14, 24, 16, 16, 18, 8, 26, 10])
    for i, r in enumerate(sample, 1):
        shown_n = len(grouped[patient_key(r)]) if grouped is not None else 1
        _append(key, [i, rcode(i) or review_id(r, unit), review_id(r, unit), r.meta.get("MRN", ""),
                      r.meta.get("Accession", ""), r.classification, r.score, review_id(r, "report"), shown_n])
    cw = kb.create_sheet("Crosswalk")
    _header(cw, ["Review ID shown", "Review ID", "MRN", "Report ID shown", "Report", "Accession"],
            [14, 26, 16, 16, 30, 16])
    for row in crosswalk:
        _append(cw, [row.get(k, "") for k in ("Review ID shown", "Review ID", "MRN", "Report ID shown", "Report",
                                               "Accession")])
    rc = kb.create_sheet("Reviewer copies")
    _header(rc, [COPY_ID, "Copy #", REVIEWER, "Review ID shown", ROW_CHECK], [18, 8, 24, 16, 14])
    for row in copy_rows:
        _append(rc, [row[k] for k in (COPY_ID, "Copy #", REVIEWER, "Review ID shown", ROW_CHECK)])
    from .deid import RULESET_VERSION
    import datetime as _dt
    pv = kb.create_sheet("Privacy review")
    for row in (["Privacy review completed", "yes (every flagged passage has a decision)"],
                ["Reviewed by", (privacy_review or {}).get("acknowledged_by", "") or "—"],
                ["Export time", _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")],
                ["Redaction ruleset", RULESET_VERSION + (" (rule-based redaction ON)" if deid else
                                                         " (redaction OFF: text as written)")],
                ["Passages flagged", len(privacy_rows)],
                ["Redacted / edited / kept", f"{n_act['redact']} / {n_act['edit']} / {n_act['keep']}"],
                ["Limitation", "Automated checks miss identifiers they have no pattern for. This is not certified "
                               "de-identification."], []):
        _append(pv, row)
    _header_row = ["Review ID / Report ID shown", "Category", "Text around it (before the decision)", "Decision",
                   "Replacement text", "Reason for keeping"]
    _append(pv, _header_row)
    for row in privacy_rows:
        _append(pv, list(row))
    if not privacy_rows:
        _append(pv, ["", "", "Nothing flagged. This does NOT mean the text has no identifiers."])
    ds = kb.create_sheet("Sampling design")
    for k, v in design.items():
        if k not in ("strata", "sampled"):
            _append(ds, [k, str(v)])
    _append(ds, [])
    cols = list(design["strata"][0].keys())
    _header(ds, cols, [22, 10, 10, 10, 20, 16])
    for row in design["strata"]:
        _append(ds, [round(v, 4) if isinstance(v, float) else ("—" if v is None else v) for v in row.values()])
    _append(ds, [])
    for rid in design.get("sampled", []):
        _append(ds, ["Sampled review ID", rid])
    expect = {"Design ID": design["Design ID"], "Cohort fingerprint": design.get("Cohort fingerprint"),
              MAPPING_DIGEST: design[MAPPING_DIGEST], "units": len(sample)}
    return _write_review_pair(_reviewer_savers(wb, ws.title, copies, dests), kb, dest_key, expect, overwrite)


def reviewer_names(reviewers):
    """Named reviewers, one workbook each (1.8.8 F2). Names must be non-empty and distinct (case-insensitive)."""
    names = [str(n).strip() for n in (reviewers or ["Reviewer 1"])]
    if not names or any(not n for n in names):
        raise ReviewExportError("Every reviewer needs a name or initials.")
    if len({n.casefold() for n in names}) != len(names):
        raise ReviewExportError("Two reviewers have the same name; each reviewer copy must be distinct.")
    if any(len(n) > 60 or any(c in n for c in '\\/:*?"<>|') for n in names):
        raise ReviewExportError('Reviewer names cannot contain \\ / : * ? " < > | or be longer than 60 characters.')
    return names


def reviewer_paths(path, names):
    """One workbook path per reviewer: the chosen name for a single reviewer, else '<name> - <reviewer>.xlsx'."""
    p = Path(path)
    if len(names) == 1:
        return [p]
    return [p.with_name(f"{p.stem} - {n}{p.suffix or '.xlsx'}") for n in names]


def _reviewer_savers(wb, sheet, copies, dests):
    """(destination, writer) per reviewer copy; only _write_review_pair calls the writers, inside the transaction."""
    from .research import COPY_ID, REVIEWER
    savers = [(dests[0], wb.save)]
    if len(copies) > 1:
        import io
        buf = io.BytesIO()
        wb.save(buf)                     # in memory only: the copies are built from it
        for (cid, name, toks), dest in zip(copies[1:], dests[1:]):
            savers.append((dest, _copy_saver(buf.getvalue(), sheet, cid, name, toks, COPY_ID, REVIEWER)))
    return savers


def _copy_saver(data, sheet, cid, name, toks, copy_key, reviewer_key):
    """Writer for a further reviewer copy: the first copy with its own copy ID, reviewer and row check codes."""
    def save(dest):
        import io
        from openpyxl import load_workbook
        wb2 = load_workbook(io.BytesIO(data))
        ws2 = wb2[sheet]
        col = ws2.max_column
        for i, t in enumerate(toks, 2):
            ws2.cell(row=i, column=col).value = t
        for row in wb2["About"].iter_rows(min_col=1, max_col=2):
            if row[0].value == copy_key:
                row[1].value = cid
            elif row[0].value == reviewer_key:
                row[1].value = name
        wb2.save(dest)
    return save


PRIVACY_ACTIONS = ("redact", "edit", "keep")


def review_privacy_items(sample, results, policy, unit, deid=True):
    """Every passage of the text a reviewer would see that the automated check flags (1.8.8 F7): a list of
    {"key", "report", "category", "start", "end", "passage", "context"}. The key ties a decision to this exact
    passage of this exact report text."""
    from .deid import _snip, deidentify_for_review, privacy_spans
    from .eligibility import eligible
    from .research import patient_key, review_id
    if unit == "patient" and results is not None:
        keys = {patient_key(r) for r in sample}
        reps = [r for r in eligible(results, policy) if patient_key(r) in keys]
    else:
        reps = list(sample)
    out = []
    for r in reps:
        t = deidentify_for_review(r.text, r) if deid else (r.text or "")
        rk = review_id(r, "report")
        for cat, a, b in privacy_spans(t):
            out.append({"key": f"{rk}|{a}|{b}|{cat}", "report": rk, "category": cat, "start": a, "end": b,
                        "passage": t[a:b], "context": _snip(t, a, b, 60)})
    return out


def check_privacy_review(items, privacy_review):
    """The decision for every flagged passage, or ReviewExportError (nothing written). privacy_review =
    {"decisions": {key: {"action": "redact" | "edit" | "keep", "text": replacement, "reason": why kept}},
    "acknowledged_by": name}. Keeping a passage needs a reason; editing needs replacement text."""
    if not items:
        return {}
    if not privacy_review:
        raise ReviewExportError(f"{len(items)} passage(s) flagged by the privacy check have not been reviewed. A "
                                "passage-level privacy review is required before the reviewer workbook is written.")
    dec = privacy_review.get("decisions") or {}
    problems = []
    for it in items:
        d = dec.get(it["key"])
        if not d or d.get("action") not in PRIVACY_ACTIONS:
            problems.append(f"no decision for “{it['passage']}”")
        elif d["action"] == "keep" and not str(d.get("reason") or "").strip():
            problems.append(f"“{it['passage']}” is kept without a reason")
        elif d["action"] == "edit" and not str(d.get("text") or "").strip():
            problems.append(f"“{it['passage']}” is edited to empty text (choose redact instead)")
    stale = set(dec) - {it["key"] for it in items}
    if stale:
        problems.append(f"{len(stale)} decision(s) refer to passages that are no longer in the text (review again)")
    if problems:
        raise ReviewExportError("The privacy review is incomplete; nothing was written.\n• " + "\n• ".join(problems[:10])
                                + (f"\n• … and {len(problems) - 10} more" if len(problems) > 10 else ""))
    return dec


def review_privacy_preview(sample, results, policy, unit, deid=True):
    """Before exporting: which possible identifiers the automated check still sees in the text the reviewer
    would get. Returns {"reports": n, "deid": bool, "flags": {category: count}}. Counts only; nothing certified."""
    from .deid import deidentify_for_review, privacy_scan
    from .eligibility import eligible
    from .research import patient_key
    if unit == "patient" and results is not None:
        keys = {patient_key(r) for r in sample}
        reps = [r for r in eligible(results, policy) if patient_key(r) in keys]
    else:
        reps = list(sample)
    flags = {}
    for r in reps:
        for cat, _s in privacy_scan(deidentify_for_review(r.text, r) if deid else r.text):
            flags[cat] = flags.get(cat, 0) + 1
    return {"reports": len(reps), "deid": bool(deid), "flags": flags}


def _check_review_pair(wb_path, key_path, expect):
    """Re-read both written files and prove they are one pair: same Design ID, cohort fingerprint, mapping digest
    (recomputed from the key's crosswalk) and number of review units. Raises ReviewExportError otherwise."""
    from openpyxl import load_workbook
    from .research import MAPPING_DIGEST, mapping_digest, read_design
    try:
        wb = load_workbook(wb_path, read_only=True)
        try:                    # always close: an open read-only workbook blocks the later rename on Windows
            about = {r[0]: r[1] for r in wb["About"].iter_rows(values_only=True) if r and r[0]}
            first = wb[wb.sheetnames[0]]
            n_wb = sum(1 for r in first.iter_rows(min_row=2, values_only=True) if r and r[1])
        finally:
            wb.close()
        d = read_design(key_path)
        kb = load_workbook(key_path, read_only=True)
        try:
            n_key = sum(1 for r in kb["Accio key"].iter_rows(min_row=2, values_only=True) if r and r[0] is not None)
        finally:
            kb.close()
    except ReviewExportError:
        raise
    except Exception as e:        # noqa: BLE001 - any unreadable file fails the check
        raise ReviewExportError(f"The written files could not be read back for checking ({type(e).__name__}).")
    problems = []
    if str(about.get("Design ID")) != expect["Design ID"] or d.get("Design ID") != expect["Design ID"]:
        problems.append("Design ID")
    if d.get("Cohort fingerprint") != expect["Cohort fingerprint"]:
        problems.append("cohort fingerprint")
    if (str(about.get(MAPPING_DIGEST)) != expect[MAPPING_DIGEST] or d.get(MAPPING_DIGEST) != expect[MAPPING_DIGEST]
            or mapping_digest(d.get("Design ID"), d.get("Cohort fingerprint"), d.get("Unit"),
                              d.get("crosswalk_rows", []), d.get("copies_rows")) != expect[MAPPING_DIGEST]):
        problems.append("mapping digest")
    if not problems:
        from .research import KeyMismatchError, translate_verified
        try:
            translate_verified({}, d, read_review_workbook(wb_path))
        except (KeyMismatchError, ValueError) as e:
            problems.append(f"row integrity ({e})")
    if not (n_wb == n_key == expect["units"]):
        problems.append(f"review-unit count (workbook {n_wb}, key {n_key}, sample {expect['units']})")
    if problems:
        raise ReviewExportError("The written workbook and key file did not check out as one pair ("
                                + ", ".join(problems) + "); nothing was published.")


def _write_review_pair(savers, kb, dest_key, expect, overwrite):
    """Publish the workbook and key as one checked pair (1.8.8, F5). Both are written into a transaction folder in
    Accio's protected area (transact.py) - never into the destination folder - and checked as a pair. Existing
    files are moved into that folder (not deleted), the new files are copied next to their destination under a
    temporary name and renamed into place, and the published pair is checked again. Any handled failure rolls
    back; a crash leaves a journal that Accio offers to recover at the next start. If the rollback itself fails,
    ReviewExportIncomplete names the recovery folder."""
    from .transact import Transaction
    try:
        dest_key.parent.mkdir(parents=True, exist_ok=True)
        for d_, _s in savers:
            d_.parent.mkdir(parents=True, exist_ok=True)
        roles = {("workbook" if i == 0 else f"workbook-{i + 1}"): d for i, (d, _s) in enumerate(savers)}
        tx = Transaction("review export", {**roles, "key": dest_key})
    except OSError as e:
        raise ReviewExportError(f"Cannot prepare the export ({type(e).__name__}: {e}); nothing was written.") from e
    try:
        try:
            for role, (_d, save) in zip(roles, savers):
                save(tx.new_path(role))
            kb.save(tx.new_path("key"))
        except OSError as e:
            raise ReviewExportError(f"Writing the files failed ({type(e).__name__}: {e}); nothing was published "
                                    "and existing files were not touched.") from e
        tx.generated()
        _check_copies_distinct([tx.new_path(r) for r in roles])
        for role in roles:
            _check_review_pair(tx.new_path(role), tx.new_path("key"), expect)
        tx.set_state("validated")
        try:
            tx.preserve_originals(overwrite)
            tx.publish()
        except FileExistsError as e:
            raise ReviewExportError(f"“{e}” appeared while exporting; nothing was published.") from e
        except PermissionError as e:
            raise _locked(e, Path(getattr(e, "filename2", None) or getattr(e, "filename", None) or "").name
                          or "A destination file") from e
        except OSError as e:
            raise ReviewExportError(f"Publishing the files failed ({type(e).__name__}: {e}); nothing was changed "
                                    "(any previous files were restored).") from e
        for d in roles.values():
            _check_review_pair(d, dest_key, expect)
    except BaseException as e:
        tx.journal["errors"].append(f"{type(e).__name__}: {e}")
        problems = tx.rollback()
        if problems:
            raise ReviewExportIncomplete(
                "Export failed and could not be fully undone. Do NOT give either file to a reviewer. "
                + "; ".join(problems) + f". Your previous files and the journal are in the recovery folder “{tx.dir}”;"
                " Accio will offer to restore them the next time it starts.") from e
        err = tx.discard()
        if err:
            if isinstance(e, ReviewExportError):
                raise ReviewExportError(f"{e}\n\n{err}") from e
        if isinstance(e, OSError):       # e.g. the disk failed while the journal was written: rolled back above
            raise ReviewExportError(f"The export failed ({type(e).__name__}: {e}); it was undone, nothing was "
                                    "published and existing files were not changed." + (f"\n\n{err}" if err else "")
                                    ) from e
        raise
    info = tx.finish()
    res = ExportResult((savers[0][0], dest_key))
    res.txid, res.previous_dir, res.cleanup_error = tx.txid, info["previous_dir"], info["cleanup_error"]
    res.workbooks = [d for d, _s in savers]
    return res


def _check_copies_distinct(paths):
    """Every reviewer copy must have its own copy ID and its own row check codes."""
    from .research import COPY_ID, norm_token
    seen_ids, seen_tok = set(), set()
    for p in paths:
        info = read_review_workbook(p)
        if not info[COPY_ID] or info[COPY_ID] in seen_ids:
            raise ReviewExportError("Two reviewer copies share a copy ID; nothing was published.")
        seen_ids.add(info[COPY_ID])
        toks = {norm_token(t) for _a, t in info["rows"]}
        if toks & seen_tok:
            raise ReviewExportError("Two reviewer copies share row check codes; nothing was published.")
        seen_tok |= toks


def verify_published_pair(destinations):
    """Used by start-up recovery before keeping files from an interrupted export: the published files must check
    out as one pair against the key's own design."""
    from openpyxl import load_workbook
    from .research import MAPPING_DIGEST, read_design
    d = read_design(destinations["key"])
    kb = load_workbook(destinations["key"], read_only=True)
    try:
        n = sum(1 for r in kb["Accio key"].iter_rows(min_row=2, values_only=True) if r and r[0] is not None)
    finally:
        kb.close()
    for role, dest in destinations.items():
        if role.startswith("workbook"):
            _check_review_pair(Path(dest), Path(destinations["key"]),
                               {"Design ID": d.get("Design ID"), "Cohort fingerprint": d.get("Cohort fingerprint"),
                                MAPPING_DIGEST: d.get(MAPPING_DIGEST), "units": n})


def _study_summary(wb, results, profile, prows, mrows, frows, removed, flow, deid, stable_pct, policy=None):
    """Patient flow, a characteristics table by patient class, and a methods paragraph."""
    from .research import date_key
    ss = wb.create_sheet("Study summary")
    for col, w in (("A", 44), ("B", 22), ("C", 22), ("D", 22), ("E", 22)):
        ss.column_dimensions[col].width = w
    bold = Font(bold=True, size=13, color=NAVY)

    def title(t):
        c = WriteOnlyCell(ss, value=t)
        c.font = bold
        ss.append([])
        ss.append([c])

    pc = Counter(d["Patient classification"] for d in prows)
    title("Patient flow")
    steps = []
    if "rows" in flow:
        steps.append(("Rows / files read", flow["rows"]))
    if flow.get("unreadable"):
        steps.append(("  − documents that could not be read (see Not analysed)", flow["unreadable"]))
    if flow.get("empty"):
        steps.append(("  − rows with no report text", flow["empty"]))
    if flow.get("filtered"):
        steps.append(("  − excluded by date / exam filters", flow["filtered"]))
    if removed:
        steps.append(("  − duplicate reports removed", len(removed)))
    from .eligibility import DEFAULT_POLICY, exclusion_reason
    policy = policy or DEFAULT_POLICY
    left = Counter(exclusion_reason(r, policy).partition(":")[0] for r in results)
    steps.append(("Reports analysed (all listed in Results)", len(results)))
    for why, n_ in sorted(left.items()):
        if why:
            steps.append((f"  − {why} (not counted in patient / research analyses; see Exclusions)", n_))
    steps.append(("Reports in research analyses", left.get("", 0)))
    steps.append(("Patients", len(prows)))
    steps += [(f"  → {k}", pc.get(k, 0)) for k in ("Likely", "Possible", "Unlikely")]
    steps.append(("Patients with 2 or more reports", sum(1 for d in prows if d["Reports"] > 1)))
    for label, v in steps:
        a, b = _wcells(ss, [label, v])
        if label.startswith("  → "):
            a.fill = FILLS[label[4:]]
        ss.append([a, b])

    title("Characteristics by patient classification")
    by = {k: [d for d in prows if d["Patient classification"] == k] for k in ("Likely", "Possible", "Unlikely")}
    by["All"] = prows
    res_by_mrn = {}
    from .research import NO_MRN, patient_key
    shown = {}
    for r in results:
        if not exclusion_reason(r, policy):
            k = patient_key(r)
            shown.setdefault(k, r.meta.get("MRN") or NO_MRN + (r.source or r.report_id))
            res_by_mrn.setdefault(shown[k], []).append(r)
    head = _wcells(ss, ["", "Likely", "Possible", "Unlikely", "All"], fill=HEAD_FILL, font=HEAD_FONT)
    ss.append(head)

    def line(label, fn):
        ss.append(_wcells(ss, [label] + [fn(by[k]) for k in ("Likely", "Possible", "Unlikely", "All")]))

    def reps(group):
        return [r for d in group for r in res_by_mrn.get(d["MRN"], [])]
    line("Patients, n", lambda g: len(g))
    line("Reports per patient, median [IQR]", lambda g: _median_iqr([d["Reports"] for d in g]))
    line("Max score, median [IQR]", lambda g: _median_iqr([d["Max score"] for d in g]))

    def drange(g):
        ds = sorted(date_key(r.meta.get("Report date", ""))[:10] for r in reps(g) if r.meta.get("Report date"))
        return f"{ds[0]} to {ds[-1]}" if ds else ""
    line("Report dates", drange)
    if any(r.meta.get("Exam") for r in results):
        line("Most common exams", lambda g: "; ".join(f"{e} ({n})" for e, n in Counter(
            r.meta.get("Exam", "") for r in reps(g) if r.meta.get("Exam")).most_common(3)))
    for m in getattr(profile, "measurements", []):
        line(f"{m.name}: largest per patient, median [IQR]",
             lambda g, m=m: _median_iqr([max(v) for v in ([r.measures[m.name] for r in reps([d])
                                                            if m.name in r.measures] for d in g) if v]))
        line(f"{m.name}: increased / stable / decreased over time", lambda g, m=m: (lambda t: (
            f"{t['Increased']} / {t['Stable']} / {t['Decreased']}" if sum(t.values()) else ""))(Counter(
                d["Trend"] for d in mrows if d["Measurement"] == m.name
                and d["MRN"] in {x["MRN"] for x in g})))

    title("Methods text (edit before use)")
    parts = []
    marked = sum(1 for r in results if r.meta.get("Duplicate"))
    suspected = sum(1 for r in results if r.meta.get("Duplicate check"))
    if removed or marked or suspected:
        parts.append("Duplicate reports were identified by explicit rules: identical files (same SHA-256), the "
                     "same patient (medical record numbers compared ignoring spaces and leading zeros) with the "
                     "same date and text, earlier versions of the same accession number within one patient (the "
                     "longest report was kept), and same-day reports wholly contained in another report of the "
                     "same patient. Reports without a medical record number were never treated as the same "
                     "patient. "
                     + (f"{len(removed)} confirmed duplicates were moved out of the results. " if removed else "")
                     + (f"{marked} confirmed duplicates were kept in the results but " +
                        ("excluded from" if policy != "include_all" else "included in") +
                        " patient-level and research analyses. " if marked else "")
                     + (f"{suspected} further reports with identical text but no proof of duplication (other date, "
                        "other or missing medical record number) were flagged for review and "
                        + ("excluded." if policy == "exclude_confirmed_and_suspected" else "retained.")
                        if suspected else ""))
    if mrows or frows:
        parts.append("For patients with more than one report, reports were ordered by date. For each "
                     "measurement, the change from the first to the last available value was classified as "
                     f"increased or decreased when it exceeded {stable_pct:g}% of the first value (or the "
                     "measurement's predefined minimum change, if larger), and otherwise as stable; series that "
                     "rose and fell beyond this margin with no net change were classified as fluctuating. "
                     "Findings were classified as new, resolved or persistent by comparing the first and last "
                     "report.")
    if deid:
        parts.append("Report text was de-identified with pattern rules (names after titles or labels, dates, "
                     "telephone numbers, e-mail addresses, postcodes and long identification numbers) and checked "
                     "manually before sharing.")
    if not parts:
        parts.append("See Export & Reports for the classification methods paragraph.")
    for ptxt in parts:
        c = WriteOnlyCell(ss, value=ptxt)
        c.alignment = Alignment(wrap_text=True, vertical="top")
        ss.append([c])
