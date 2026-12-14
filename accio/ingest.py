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


def read_table(path: str | Path, text_col: str, id_col: str | None = None, sheet: str | None = None):
    """Yield (id, source, text) from a spreadsheet, one report per row."""
    path = Path(path)
    rows = _table_rows(path, sheet)
    if not rows:
        return
    header = [str(c) if c is not None else f"Column {i+1}" for i, c in enumerate(rows[0])]
    ti = header.index(text_col)
    ii = header.index(id_col) if id_col and id_col in header else None
    for n, r in enumerate(rows[1:], start=2):
        text = r[ti] if ti < len(r) else None
        if text is None or str(text).strip() == "":
            continue
        rid = r[ii] if ii is not None and ii < len(r) and r[ii] is not None else f"row {n}"
        yield str(rid), f"{path.name} row {n}", str(text)
