"""Write Accio results to a formatted Excel workbook."""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime

from openpyxl import Workbook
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


def export(results, profile, path, include_text=True, run_info: dict | None = None):
    wb = Workbook()

    # ---------------- Results ----------------
    ws = wb.active
    ws.title = "Results"
    meta_keys = [k for k in ("MRN", "Accession", "Report date") if any(k in r.meta for r in results)]
    first = meta_keys or ["Report ID"]
    cols = first + ["Source", "Classification", "Score", "Requirement met",
                    "Concepts found", "Key evidence", "Negated mentions"]
    widths = [16] * len(first) + [24, 14, 8, 12, 40, 70, 40]
    cls_col = len(first) + 2
    ai_keys = [k for k in ("AI verdict", "AI confidence", "AI evidence", "AI model")
               if any(k in r.meta for r in results)]
    cols += ["Change over time"] + ai_keys
    widths += [22] + [12, 10, 60, 14][:len(ai_keys)]
    if include_text:
        cols.append("Report (highlighted)")
        widths.append(90)
    _header(ws, cols, widths)
    for r in results:
        affirmed = [h for h in r.hits if not h.negated]
        evidence = " | ".join(dict.fromkeys(
            f"[{h.concept}] {h.sentence}" + (f" ({h.status})" if h.status != "affirmed" else "")
            for h in affirmed))
        negated = " | ".join(dict.fromkeys(f"{h.concept}: {h.term}" for h in r.hits if h.negated))
        concepts = ", ".join(f"{k} ({v:+g})" for k, v in sorted(r.found.items(), key=lambda kv: -kv[1]))
        ids = [r.meta.get(k, "") for k in meta_keys] if meta_keys else [r.report_id]
        changes = ", ".join(dict.fromkeys(f"{h.concept}: {h.change}" for h in r.hits if h.change and not h.negated))
        row = ids + [r.source, r.classification, r.score,
               "Yes" if r.requirement_met else "No", concepts, evidence[:MAX_CELL], negated[:MAX_CELL],
               changes] + [r.meta.get(k, "") for k in ai_keys]
        _append(ws, row)
        rown = ws._current_row
        if include_text:
            ws.cell(row=rown, column=len(cols)).value = _highlighted(r.text, r.hits)
        ws.cell(row=rown, column=cls_col).fill = FILLS.get(r.classification)
        for c in range(1, len(cols) + 1):
            ws.cell(row=rown, column=c).alignment = Alignment(vertical="top", wrap_text=c >= cls_col + 3)
    ws.auto_filter.ref = ws.dimensions

    # ---------------- Evidence ----------------
    ev = wb.create_sheet("Evidence")
    _header(ev, ["MRN / Report ID", "Accession", "Concept", "Matched text", "Status", "Change", "Section", "Points",
                 "Sentence"], [16, 16, 22, 24, 18, 11, 12, 8, 100])
    for r in results:
        for h in r.hits:
            _append(ev, [r.meta.get("MRN", r.report_id), r.meta.get("Accession", ""), h.concept, h.term, h.status,
                       h.change, h.section, h.contribution, h.sentence[:MAX_CELL]])
    ev.auto_filter.ref = ev.dimensions

    # ---------------- Summary ----------------
    sm = wb.create_sheet("Summary", 0)
    sm.column_dimensions["A"].width = 30
    sm.column_dimensions["B"].width = 14
    sm.column_dimensions["C"].width = 12
    sm["A1"] = f"Accio v{__version__} — {profile.name}"
    sm["A1"].font = Font(bold=True, size=16, color=NAVY)
    sm["A2"] = f"Generated {datetime.now():%Y-%m-%d %H:%M} · {len(results)} reports"
    sm["A4"], sm["B4"], sm["C4"] = "Classification", "Reports", "%"
    for c in ("A4", "B4", "C4"):
        sm[c].fill, sm[c].font = HEAD_FILL, HEAD_FONT
    counts = Counter(r.classification for r in results)
    n = max(len(results), 1)
    for i, k in enumerate(["Likely", "Possible", "Unlikely"], start=5):
        sm.cell(row=i, column=1, value=k).fill = FILLS[k]
        sm.cell(row=i, column=2, value=counts.get(k, 0))
        sm.cell(row=i, column=3, value=counts.get(k, 0) / n).number_format = "0.0%"

    sm["A10"], sm["B10"] = "Concept", "Reports with it"
    for c in ("A10", "B10"):
        sm[c].fill, sm[c].font = HEAD_FILL, HEAD_FONT
    cc = Counter(k for r in results for k, v in r.found.items() if v > 0)
    row = 11
    for c in profile.concepts:
        sm.cell(row=row, column=1, value=c.name)
        sm.cell(row=row, column=2, value=cc.get(c.name, 0))
        row += 1

    chart = BarChart()
    chart.title = "Classification"
    chart.add_data(Reference(sm, min_col=2, min_row=4, max_row=7), titles_from_data=True)
    chart.set_categories(Reference(sm, min_col=1, min_row=5, max_row=7))
    chart.legend = None
    chart.height, chart.width = 7, 12
    sm.add_chart(chart, "E4")

    # ---------------- Patients ----------------
    rows = patient_rollup(results)
    pt = wb.create_sheet("Patients", 1)
    keys = list(rows[0].keys()) if rows else ["MRN"]
    _header(pt, keys, [16, 9, 13, 14, 20, 10, 16, 20, 24])
    for d in rows:
        _append(pt, [d[k] for k in keys])
        pt.cell(row=pt._current_row, column=keys.index("Patient classification") + 1).fill = FILLS[d["Patient classification"]]
    pt.auto_filter.ref = pt.dimensions
    pc = Counter(d["Patient classification"] for d in rows)
    sm["E20"] = "Patients"
    sm["E20"].font = Font(bold=True)
    for i, k in enumerate(["Likely", "Possible", "Unlikely"], start=21):
        sm.cell(row=i, column=5, value=k).fill = FILLS[k]
        sm.cell(row=i, column=6, value=pc.get(k, 0))
    sm.cell(row=24, column=5, value="Unique patients")
    sm.cell(row=24, column=6, value=len(rows))

    # ---------------- Run info (provenance) ----------------
    ri = wb.create_sheet("Run info")
    ri.column_dimensions["A"].width = 30
    ri.column_dimensions["B"].width = 90
    info = {"Accio version": __version__, "Run date": f"{datetime.now():%Y-%m-%d %H:%M:%S}",
            "Profile": profile.name, "Profile SHA-256": sha256_profile(profile),
            "Reports analysed": len(results), "Unique patients": len(rows)}
    info.update(run_info or {})
    from .engine import F_HISTORICAL, F_HISTORY_SECTION, F_PROBABLE, F_UNCERTAIN
    info.update({"Weight: uncertain": F_UNCERTAIN, "Weight: probable": F_PROBABLE,
                 "Weight: historical": F_HISTORICAL, "Weight: clinical-history section": F_HISTORY_SECTION,
                 "Weight: impression section": profile.impression_bonus})
    _header(ri, ["Item", "Value"], [30, 90])
    for k, v in info.items():
        _append(ri, [k, str(v)])

    # ---------------- Profile ----------------
    pf = wb.create_sheet("Profile used")
    pf.column_dimensions["A"].width = 120
    pf["A1"] = "The exact search profile used for this run (for reproducibility):"
    pf["A1"].font = Font(bold=True)
    for i, line in enumerate(json.dumps(profile.to_dict(), indent=2, ensure_ascii=False).splitlines(), 2):
        pf.cell(row=i, column=1, value=line).font = Font(name="Consolas")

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
        _append(ws, ["Accio class", "Cases in cohort", "Labelled", "Weight (cases represented by each)"])
        for c in ws[ws._current_row]:
            c.fill, c.font = HEAD_FILL, HEAD_FONT
        for c in ("Likely", "Possible", "Unlikely"):
            _append(ws, [c, val["cohort"][c], val["sampled"][c], round(val["weights"][c], 2)])
        _append(ws, [])
        _append(ws, ["Methods", "Because the reference-standard sample was stratified by Accio class, each labelled case "
                     "was weighted by the inverse of its class sampling fraction (cohort count / labelled count) to "
                     "estimate cohort-level accuracy; 95 % confidence intervals were obtained by stratified bootstrap "
                     "(1,000 resamples, seed 2026)."])
    elif val.get("weighted_note"):
        _append(ws, ["Corrected for sampling", val["weighted_note"]])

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


def export_review(sample, path):
    """Blinded review sheet: the reviewer sees the report, not Accio's answer."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Review"
    _header(ws, ["Review #", "MRN", "Accession", "Report date", "Report text", "Reviewer label (1 = yes, 0 = no)",
                 "Reviewer notes"], [9, 16, 16, 13, 100, 16, 40])
    for i, r in enumerate(sample, 1):
        _append(ws, [i, r.meta.get("MRN", r.report_id), r.meta.get("Accession", ""), r.meta.get("Report date", ""),
                   r.text[:MAX_CELL], "", ""])
        for c in ws[ws._current_row]:
            c.alignment = Alignment(vertical="top", wrap_text=True)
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
    _header(key, ["Review #", "MRN", "Accession", "Accio classification", "Score"], [9, 16, 16, 18, 8])
    for i, r in enumerate(sample, 1):
        _append(key, [i, r.meta.get("MRN", r.report_id), r.meta.get("Accession", ""), r.classification, r.score])
    kb.save(key_path)
    return path, key_path
