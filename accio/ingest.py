"""Read reports from folders of documents or from spreadsheets."""
from __future__ import annotations

import codecs
import csv
import io
import re
from pathlib import Path

DOC_EXT = {".txt", ".text", ".rtf", ".docx", ".pdf"}
TABLE_EXT = {".xlsx", ".xlsm", ".csv"}


def decode_bytes(raw: bytes) -> str:
    """Decode text bytes without silent mojibake: honour UTF-8/16/32 byte-order marks first (Windows
    "Unicode text" exports are UTF-16), then strict UTF-8, then Windows-1252."""
    for bom, enc in ((codecs.BOM_UTF32_LE, "utf-32"), (codecs.BOM_UTF32_BE, "utf-32"),
                     (codecs.BOM_UTF8, "utf-8-sig"), (codecs.BOM_UTF16_LE, "utf-16"),
                     (codecs.BOM_UTF16_BE, "utf-16")):
        if raw.startswith(bom):
            return raw.decode(enc, "replace")
    if raw[:200].count(b"\x00") > 20:            # UTF-16 without BOM
        return raw.decode("utf-16-le" if raw[1:2] == b"\x00" else "utf-16-be", "replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace")


def read_rtf(raw: str) -> str:
    """Minimal RTF → text: keeps body text and accents (\\'e9, \\uN), drops formatting groups
    (font/colour tables, pictures …). The previous version deleted the whole document."""
    skip_dest = {"fonttbl", "colortbl", "stylesheet", "info", "pict", "header", "footer", "listtable",
                 "listoverridetable", "rsidtbl", "generator", "themedata", "colorschememapping",
                 "datastore", "latentstyles", "xmlnstbl", "mmathPr"}
    out, stack, skip, uc_skip = [], [], False, 0
    i, n = 0, len(raw)
    tok = re.compile(r"\\([a-zA-Z]+)(-?\d+)? ?|\\'([0-9a-fA-F]{2})|\\([^a-zA-Z])|([{}])|([^\\{}]+)", re.S)
    for m in tok.finditer(raw):
        word, num, hexc, sym, brace, plain = m.groups()
        if brace == "{":
            stack.append(skip)
        elif brace == "}":
            skip = stack.pop() if stack else False
        elif skip:
            continue
        elif word:
            if word in skip_dest:
                skip = True
            elif word in ("par", "line", "row"):
                out.append("\n")
            elif word in ("tab", "cell"):
                out.append("\t")
            elif word == "u" and num:
                out.append(chr(int(num) % 65536))
                uc_skip = 1
        elif hexc:
            if uc_skip:
                uc_skip -= 1
            else:
                out.append(bytes([int(hexc, 16)]).decode("cp1252", "replace"))
        elif sym == "*":
            skip = True
        elif sym in ("\\", "{", "}"):
            out.append(sym)
        elif sym == "~":
            out.append("\u00a0")
        elif plain:
            if uc_skip:
                plain, uc_skip = plain[1:], 0
            out.append(plain.replace("\r", "").replace("\n", ""))
    return "".join(out)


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
    txt = decode_bytes(path.read_bytes())
    if ext == ".rtf" and txt.lstrip().startswith("{\\rtf"):
        txt = read_rtf(txt)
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


def _header_names(row) -> list[str]:
    """Column names, made unique: two columns both called "Report" used to map to the first one."""
    names, seen = [], {}
    for i, c in enumerate(row):
        n = str(c).strip() if c is not None and str(c).strip() else f"Column {i+1}"
        if n in seen:
            seen[n] += 1
            n = f"{n} ({seen[n]})"
        else:
            seen[n] = 1
        names.append(n)
    return names


def table_columns(path: str | Path, sheet: str | None = None) -> list[str]:
    rows = _table_rows(Path(path), sheet, limit=1)
    return _header_names(rows[0]) if rows else []


def sheet_names(path: str | Path) -> list[str]:
    path = Path(path)
    if path.suffix.lower() == ".csv":
        return []
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True)
    names = wb.sheetnames
    wb.close()
    return names


def _iter_rows(path: Path, sheet=None):
    """Stream rows (lists) from a CSV or Excel sheet without holding the whole sheet in memory."""
    if path.suffix.lower() == ".csv":
        txt = decode_bytes(path.read_bytes())
        try:
            dialect = csv.Sniffer().sniff(txt[:4096], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        # read from a stream, not splitlines(): report cells contain line breaks inside quotes
        yield from csv.reader(io.StringIO(txt, newline=""), dialect)
        return
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb[sheet] if sheet else wb.worksheets[0]
        for r in ws.iter_rows(values_only=True):
            yield list(r)
    finally:
        wb.close()


def _table_rows(path: Path, sheet=None, limit=None):
    from itertools import islice
    it = _iter_rows(Path(path), sheet)
    try:
        return list(islice(it, limit) if limit else it)
    finally:
        it.close()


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
    header = _header_names(rows[0])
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
    rows = _iter_rows(path, sheet)
    first = next(rows, None)
    if first is None:
        return
    header = _header_names(first)
    idx = {name: (header.index(col) if col and col in header else None)
           for name, col in (("text", text_col), ("MRN", id_col), ("Accession", accession_col),
                             ("Report date", date_col))}
    ti = idx["text"]
    if ti is None:
        raise ValueError(f"Column '{text_col}' not found in the spreadsheet.")

    def cell(r, i):
        return _fmt(r[i]) if i is not None and i < len(r) else ""

    for n, r in enumerate(rows, start=2):
        text = r[ti] if ti < len(r) else None
        if text is None or str(text).strip() == "":
            continue
        meta = {k: cell(r, idx[k]) for k in ("MRN", "Accession", "Report date") if idx[k] is not None}
        rid = meta.get("MRN") or f"row {n}"
        yield rid, f"{path.name} row {n}", str(text), meta
