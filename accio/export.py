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
from .research import patient_rollup, sha256_profile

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


def _pct(t):
    p, lo, hi = t
    return "—" if p != p else f"{p:.1%}  ({lo:.1%}–{hi:.1%})"


def export_validation(val, profile, path):
    wb = Workbook()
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
        for k in ("Sensitivity", "Specificity", "PPV", "NPV", "Accuracy"):
            _append(ws, [k, _pct(sw[k]), _pct(lw[k])])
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
    _append(ws, ["Weighting performed", "yes" if val.get("weighted") else "no"])
    for label_, k_ in (("Eligible reports", "eligible reports"), ("Eligible patient units", "eligible patient units"),
                       ("Unmatched labels", "unmatched labels")):
        if k_ in val:
            _append(ws, [label_, val[k_]])
    if val.get("sampled"):
        _append(ws, ["Accio class (stratum)", "Eligible units", "Sampled units", "Labelled sampled units",
                     "Sampled units without a label", "Weight"])
        for c in ws[ws._current_row]:
            c.fill, c.font = HEAD_FILL, HEAD_FONT
        for c in ("Likely", "Possible", "Unlikely"):
            _append(ws, [c, val["cohort"][c], val["sampled"][c], val["labelled"][c], val["missing"][c],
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
        ir = wb.create_sheet("Inter-rater")
        _header(ir, ["Comparison", "Cohen's κ"], [44, 14])
        for k, v in val["inter_rater"].items():
            if k in ("n", "disagreements"):
                continue
            _append(ir, [k, round(v, 3) if v == v else "—"])
        _append(ir, ["Reports labelled by both reviewers", val["inter_rater"]["n"]])
        _append(ir, ["Reviewer disagreements (IDs)", ", ".join(val["inter_rater"]["disagreements"])[:MAX_CELL]])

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


PATIENT_LABEL_COL = "Patient-level reference label (1 = yes, 0 = no)"
ANNOTATION_COL = "Report annotation (optional; NOT used as the patient label)"


def export_review(sample, path, design=None, results=None, policy=None):
    """Blinded review workbook. Nothing from Accio's answer (class, score, evidence) is written to it.

    Report-level sample: one row per sampled report ("Review" sheet), labelled on its own.
    Patient-level sample (1.8.4): one row per sampled patient on "Patient labels", where the expert gives ONE
    longitudinal patient-level label, and every eligible report of that patient (same duplicate policy, in date
    order) on "Reports", grouped under the same Review ID with an optional per-report annotation column that is
    never read as the patient label. Earlier versions showed only the report Accio ranked highest, so the label
    was a report-level judgement of a model-selected report. results/policy are needed to list all reports;
    without them the patient's sampled report alone is shown (and the design records that)."""
    from .eligibility import DEFAULT_POLICY, eligible
    from .research import patient_key, review_id
    from .dates import date_key
    unit = (design or {}).get("Unit", "patient")
    wb = Workbook()
    ws = wb.active
    grouped = None
    if unit == "patient":
        pool = eligible(results, policy or DEFAULT_POLICY) if results is not None else list(sample)
        grouped = {}
        for r in pool:
            grouped.setdefault(patient_key(r), []).append(r)
        for r in sample:                       # a sampled unit always has at least its own report
            grouped.setdefault(patient_key(r), [r])
        for k in grouped:
            grouped[k].sort(key=lambda r: (date_key(r.meta.get("Report date", "")) == "",
                                           date_key(r.meta.get("Report date", "")), r.source or r.report_id))
        ws.title = "Patient labels"
        _header(ws, ["Review #", "Review ID", "MRN", "Reports to review", "First report date", "Last report date",
                     PATIENT_LABEL_COL, "Reviewer notes"], [9, 26, 16, 10, 14, 14, 22, 50])
        for i, r in enumerate(sample, 1):
            reps = grouped[patient_key(r)]
            dates = [x.meta.get("Report date", "") for x in reps if x.meta.get("Report date", "")]
            _append(ws, [i, review_id(r, unit), r.meta.get("MRN", ""), len(reps), min(dates, default=""),
                         max(dates, default=""), "", ""])
        rs = wb.create_sheet("Reports")
        _header(rs, ["Review #", "Review ID", "Report", "Report ID", "Report date", "Accession", "Exam",
                     "Report text", ANNOTATION_COL], [9, 26, 8, 26, 13, 16, 18, 100, 22])
        for i, r in enumerate(sample, 1):
            reps = grouped[patient_key(r)]
            for j, x in enumerate(reps, 1):
                _append(rs, [i, review_id(r, unit), f"{j} of {len(reps)}", review_id(x, "report"),
                             x.meta.get("Report date", ""), x.meta.get("Accession", ""), x.meta.get("Exam", ""),
                             x.text[:MAX_CELL], ""])
                for c in rs[rs._current_row]:
                    c.alignment = Alignment(vertical="top", wrap_text=True)
    else:
        ws.title = "Review"
        _header(ws, ["Review #", "Review ID", "MRN", "Accession", "Report date", "Report text",
                     "Reviewer label (1 = yes, 0 = no)", "Reviewer notes"], [9, 24, 16, 16, 13, 100, 16, 40])
        for i, r in enumerate(sample, 1):
            _append(ws, [i, review_id(r, unit), r.meta.get("MRN", ""), r.meta.get("Accession", ""),
                       r.meta.get("Report date", ""), r.text[:MAX_CELL], "", ""])
            for c in ws[ws._current_row]:
                c.alignment = Alignment(vertical="top", wrap_text=True)
    if design is not None:
        design["Review format"] = (
            "longitudinal: all eligible reports of each sampled patient, one patient-level label"
            if grouped is not None and results is not None else
            "single report per sampled patient (all reports not supplied)" if grouped is not None else
            "one report per sampled report")
    if design:
        ab = wb.create_sheet("About")
        _append(ab, ["Design ID", design["Design ID"]])
        _append(ab, ["Match labels on", "Review ID"])
        if grouped is not None:
            _append(ab, ["How to label", "Read every report of the patient on the Reports sheet, then give ONE "
                         "label per patient on the Patient labels sheet. Report annotations are optional and are "
                         "not used as the patient label. Do not change Review IDs."])
        else:
            _append(ab, ["Note", "Fill the label column on the Review sheet; do not change Review IDs."])
    wb.save(path)
    # Accio's answers go to a SEPARATE file: a hidden sheet in the reviewer's workbook can be un-hidden with
    # one right-click, which would unblind the reviewer. (Validation does not need the key: it re-matches
    # labels to the current results by MRN/accession.)
    from pathlib import Path
    p = Path(path)
    key_path = p.with_name(p.stem + " - Accio key (do not share).xlsx")
    kb = Workbook()
    key = kb.active
    key.title = "Accio key"
    _header(key, ["Review #", "Review ID", "MRN", "Accession", "Accio classification", "Score",
                  "Accio's highest-ranked report (stratum)", "Reports shown to reviewer"], [9, 24, 16, 16, 18, 8, 26, 10])
    for i, r in enumerate(sample, 1):
        shown_n = len(grouped[patient_key(r)]) if grouped is not None else 1
        _append(key, [i, review_id(r, unit), r.meta.get("MRN", ""), r.meta.get("Accession", ""), r.classification,
                      r.score, review_id(r, "report"), shown_n])
    if design:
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
    kb.save(key_path)
    return path, key_path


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
        parts.append("See the Validate page for the classification methods paragraph.")
    for ptxt in parts:
        c = WriteOnlyCell(ss, value=ptxt)
        c.alignment = Alignment(wrap_text=True, vertical="top")
        ss.append([c])
