"""Read reports from folders of documents or from spreadsheets."""
from __future__ import annotations

import csv
from pathlib import Path

DOC_EXT = {".txt", ".text", ".rtf", ".docx", ".pdf"}
TABLE_EXT = {".xlsx", ".xlsm", ".csv"}


def read_docx(path: Path) -> str:
    """Read a Word .docx with the standard library only (no extra packages)."""
    import html
    import re
    import zipfile
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8", "ignore")
    xml = re.sub(r"</w:p>", "\n", xml)
    xml = re.sub(r"<w:tab/>", "\t", xml)
    xml = re.sub(r"<w:br/>", "\n", xml)
    return html.unescape(re.sub(r"<[^>]+>", "", xml))


def read_text_file(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".docx":
        return read_docx(path)
    if ext == ".pdf":
        from pypdf import PdfReader
        return "\n".join((pg.extract_text() or "") for pg in PdfReader(str(path)).pages)
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            txt = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if ext == ".rtf":
        import re
        txt = re.sub(r"\\par[d]?", "\n", txt)
        txt = re.sub(r"\{\\[^{}]*\}|\\[a-z]+-?\d* ?|[{}]", "", txt)
    return txt


def read_folder(folder: str | Path, recursive: bool = True):
    """Yield (id, source, text) for every supported document in a folder."""
    folder = Path(folder)
    files = folder.rglob("*") if recursive else folder.glob("*")
    for f in sorted(files):
        if f.is_file() and f.suffix.lower() in DOC_EXT and not f.name.startswith("~$"):
            try:
                yield f.stem, str(f.relative_to(folder)), read_text_file(f)
            except Exception as e:  # unreadable file -> still listed
                yield f.stem, str(f.relative_to(folder)), f"[ACCIO: could not read file: {e}]"


def table_columns(path: str | Path, sheet: str | None = None) -> list[str]:
    rows = _table_rows(Path(path), sheet, limit=1)
    return [str(c) if c is not None else f"Column {i+1}" for i, c in enumerate(rows[0])] if rows else []


def sheet_names(path: str | Path) -> list[str]:
    path = Path(path)
    if path.suffix.lower() == ".csv":
        return []
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True)
    names = wb.sheetnames
    wb.close()
    return names


def _table_rows(path: Path, sheet=None, limit=None):
    if path.suffix.lower() == ".csv":
        raw = path.read_bytes()
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                txt = raw.decode(enc)
                break
            except UnicodeDecodeError:
                pass
        try:
            dialect = csv.Sniffer().sniff(txt[:4096], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        rows = list(csv.reader(txt.splitlines(), dialect))
        return rows[:limit] if limit else rows
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb[sheet] if sheet else wb.worksheets[0]
    rows = []
    for r in ws.iter_rows(values_only=True):
        rows.append(list(r))
        if limit and len(rows) >= limit:
            break
    wb.close()
    return rows


def _fmt(v):
    from datetime import date, datetime
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M") if (v.hour or v.minute) else v.strftime("%Y-%m-%d")
    if isinstance(v, date):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return "" if v is None else str(v).strip()


def table_preview(path, sheet=None, n=8):
    """Return (header, first n data rows) for the column-mapping screen."""
    rows = _table_rows(Path(path), sheet, limit=n + 1)
    if not rows:
        return [], []
    header = [str(c) if c is not None else f"Column {i+1}" for i, c in enumerate(rows[0])]
    data = [[_fmt(r[i]) if i < len(r) else "" for i in range(len(header))] for r in rows[1:]]
    return header, data


def guess_mapping(header, data):
    """Guess which column is MRN / report text / accession / date."""
    low = [h.lower() for h in header]

    def find(keys, exclude=()):
        for i, h in enumerate(low):
            if any(k in h for k in keys) and i not in exclude:
                return i
        return None

    m = {}
    text_i = find(("report text", "report_text", "narrative", "findings", "impression", "result text", "report"))
    if text_i is None and data:  # longest average content
        lens = [sum(len(r[i]) for r in data) for i in range(len(header))]
        text_i = max(range(len(header)), key=lambda i: lens[i])
    m["Report text"] = text_i
    m["MRN"] = find(("mrn", "medical record", "patient id", "patientid", "patient_id", "hospital number",
                     "patient number", "pid"), {text_i})
    m["Accession"] = find(("accession", "acc no", "acc_no", "acc#", "acc. no", "study id"), {text_i, m["MRN"]})
    m["Report date"] = find(("date", "time", "performed", "signed"), {text_i, m["MRN"], m["Accession"]})
    return {k: header[v] for k, v in m.items() if v is not None}


def read_table(path, text_col, id_col=None, sheet=None, accession_col=None, date_col=None):
    """Yield (id, source, text, meta) from a spreadsheet, one report per row."""
    path = Path(path)
    rows = _table_rows(path, sheet)
    if not rows:
        return
    header = [str(c) if c is not None else f"Column {i+1}" for i, c in enumerate(rows[0])]
    idx = {name: (header.index(col) if col and col in header else None)
           for name, col in (("text", text_col), ("MRN", id_col), ("Accession", accession_col),
                             ("Report date", date_col))}
    ti = idx["text"]
    if ti is None:
        raise ValueError(f"Column '{text_col}' not found in the spreadsheet.")

    def cell(r, i):
        return _fmt(r[i]) if i is not None and i < len(r) else ""

    for n, r in enumerate(rows[1:], start=2):
        text = r[ti] if ti < len(r) else None
        if text is None or str(text).strip() == "":
            continue
        meta = {k: cell(r, idx[k]) for k in ("MRN", "Accession", "Report date") if idx[k] is not None}
        rid = meta.get("MRN") or f"row {n}"
        yield rid, f"{path.name} row {n}", str(text), meta
