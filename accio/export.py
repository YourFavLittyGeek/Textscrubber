"""Write Accio results to a formatted Excel workbook."""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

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
HEAD_FILL = PatternFill("solid", fgColor="4B2E83")
HEAD_FONT = Font(bold=True, color="FFFFFF")
MAX_CELL = 32000  # Excel cell limit is 32767


def _header(ws, cols, widths):
    ws.append(cols)
    for i, w in enumerate(widths, 1):
        c = ws.cell(row=1, column=i)
        c.fill, c.font = HEAD_FILL, HEAD_FONT
        c.alignment = Alignment(vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"


def _highlighted(text, hits):
    text = text[:MAX_CELL]
    if not HAS_RICH or not hits:
        return text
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
    return CellRichText(*parts)


def export(results, profile, path, include_text=True):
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
        row = ids + [r.source, r.classification, r.score,
               "Yes" if r.requirement_met else "No", concepts, evidence[:MAX_CELL], negated[:MAX_CELL]]
        ws.append(row)
        rown = ws.max_row
        if include_text:
            ws.cell(row=rown, column=len(cols)).value = _highlighted(r.text, r.hits)
        ws.cell(row=rown, column=cls_col).fill = FILLS.get(r.classification)
        for c in range(1, len(cols) + 1):
            ws.cell(row=rown, column=c).alignment = Alignment(vertical="top", wrap_text=c >= cls_col + 3)
    ws.auto_filter.ref = ws.dimensions

    # ---------------- Evidence ----------------
    ev = wb.create_sheet("Evidence")
    _header(ev, ["Report ID / MRN", "Concept", "Matched text", "Status", "Section", "Points", "Sentence"],
            [16, 22, 24, 18, 12, 8, 100])
    for r in results:
        for h in r.hits:
            ev.append([r.report_id, h.concept, h.term, h.status, h.section, h.contribution, h.sentence[:MAX_CELL]])
    ev.auto_filter.ref = ev.dimensions

    # ---------------- Summary ----------------
    sm = wb.create_sheet("Summary", 0)
    sm.column_dimensions["A"].width = 30
    sm.column_dimensions["B"].width = 14
    sm.column_dimensions["C"].width = 12
    sm["A1"] = f"Accio v1.1 — {profile.name}"
    sm["A1"].font = Font(bold=True, size=16, color="4B2E83")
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

    # ---------------- Profile ----------------
    pf = wb.create_sheet("Profile used")
    pf.column_dimensions["A"].width = 120
    pf["A1"] = "The exact search profile used for this run (for reproducibility):"
    pf["A1"].font = Font(bold=True)
    for i, line in enumerate(json.dumps(profile.to_dict(), indent=2, ensure_ascii=False).splitlines(), 2):
        pf.cell(row=i, column=1, value=line).font = Font(name="Consolas")

    wb.save(path)
    return path
