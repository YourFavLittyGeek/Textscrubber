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


EXTRACTED, EMPTY, SCANNED, PASSWORD, UNSUPPORTED, FAILED, PARTIAL = (
    "extracted", "no text in file (not analysed)", "scanned PDF: OCR required (not analysed)",
    "password-protected (not analysed)", "unsupported format (not analysed)", "extraction failed (not analysed)",
    "partially extracted")


def _pages(nums):
    return ", ".join(map(str, nums))


def extract_document(path: Path):
    """Return (text, status, detail). Text is "" unless status is EXTRACTED or PARTIAL.
    A file that cannot be read is never turned into report text: earlier versions analysed the error message
    itself, which then counted as an Unlikely report."""
    ext = path.suffix.lower()
    if ext not in DOC_EXT:
        return "", UNSUPPORTED, ext
    try:
        if ext == ".pdf":
            from pypdf import PdfReader
            reader = PdfReader(str(path))
            if reader.is_encrypted:
                try:
                    if not reader.decrypt(""):
                        return "", PASSWORD, ""
                except Exception:
                    return "", PASSWORD, ""
            pages, failed = [], []
            for n, pg in enumerate(reader.pages, 1):
                try:
                    pages.append(pg.extract_text() or "")
                except Exception:          # one damaged page: recorded, the rest is still read
                    pages.append("")
                    failed.append(n)
            if not pages:
                return "", EMPTY, "0 pages"
            blank = [n for n, t in enumerate(pages, 1) if len(t.strip()) < 20 and n not in failed]
            text = "\n".join(pages)
            if len(blank) + len(failed) == len(pages):
                return "", (FAILED if failed and not blank else SCANNED), (
                    f"{len(pages)} page(s) without a text layer" if not failed else
                    f"page(s) {_pages(failed)} could not be read; page(s) {_pages(blank) or 'none'} without text")
            if blank or failed:
                missing = (([f"page(s) {_pages(failed)} could not be read"] if failed else [])
                           + ([f"page(s) {_pages(blank)} without text (scanned or blank)"] if blank else []))
                return text, PARTIAL, f"{len(blank) + len(failed)} of {len(pages)} pages: " + "; ".join(missing)
        elif ext == ".docx":
            text = read_docx(path)
        else:
            text = decode_bytes(path.read_bytes())
            if ext == ".rtf" and text.lstrip().startswith("{\\rtf"):
                text = read_rtf(text)
    except Exception as e:      # a problem with the file, recorded and never analysed
        return "", FAILED, f"{type(e).__name__}: {e}"
    if not text.strip():
        return "", EMPTY, ""
    return text, EXTRACTED, ""


def read_text_file(path: Path) -> str:
    """Text of one document; raises ValueError when it cannot be read (see extract_document)."""
    text, status, detail = extract_document(Path(path))
    if status not in (EXTRACTED, PARTIAL):
        raise ValueError(f"{status} {detail}".strip())
    return text


FILE_DATE_RE = re.compile(r"(?<!\d)(\d{4})-?(\d{2})-?(\d{2})(?!\d)")


def date_from_name(name: str) -> str:
    """ISO date written at the start of a file name (2023-05-01 or 20230501), else "". Only year-first dates are
    read: a day-first or month-first name (03-04-2023) is ambiguous and is left undated rather than guessed."""
    m = FILE_DATE_RE.match(name.strip())
    if not m:
        return ""
    try:
        from datetime import date
        return date(int(m[1]), int(m[2]), int(m[3])).isoformat()
    except ValueError:
        return ""


def read_folder(folder: str | Path, recursive: bool = True, problems: list | None = None,
                patient_folders: bool = False):
    """Yield (id, source, text, meta) for every readable document in a folder. Files that cannot be analysed
    (scanned, empty, password-protected, failed, unsupported) are not yielded; they are appended to `problems`
    as dicts (File, Status, Detail) so they are listed and counted instead of becoming Unlikely reports.
    patient_folders: the user confirmed one subfolder per patient, so the first folder under `folder` is the
    MRN (a file directly in `folder` has no MRN). A year-first date at the start of the file name is the report
    date. Without these a folder import has no patient or date, so no patient grouping or timeline is possible."""
    import hashlib
    folder = Path(folder)
    files = folder.rglob("*") if recursive else folder.glob("*")
    for f in sorted(files):
        if not f.is_file() or f.name.startswith(("~$", ".")):
            continue
        rel = str(f.relative_to(folder))
        if f.suffix.lower() not in DOC_EXT:
            if problems is not None:
                problems.append({"File": rel, "Status": UNSUPPORTED, "Detail": f.suffix.lower() or "(none)"})
            continue
        text, status, detail = extract_document(f)
        if status not in (EXTRACTED, PARTIAL):
            if problems is not None:
                problems.append({"File": rel, "Status": status, "Detail": detail})
            continue
        h = hashlib.sha256()
        with open(f, "rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                h.update(block)
        meta = {"File SHA-256": h.hexdigest(), "Extraction status": status + (f" ({detail})" if detail else "")}
        parts = f.relative_to(folder).parts
        if patient_folders and len(parts) > 1:
            meta["MRN"] = parts[0].strip()
        d = date_from_name(f.stem)
        if d:
            meta["Report date"] = d
        yield f.stem, rel, text, meta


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
    m["Exam"] = find(("exam", "procedure", "study desc", "description", "modality", "examination"),
                     {text_i, m["MRN"], m["Accession"], m["Report date"]})
    return {k: header[v] for k, v in m.items() if v is not None}


def date_key_iso(v) -> str:
    from .dates import date_key
    return date_key(v)[:10]


def col_letter(i: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA (as Excel shows it)."""
    out = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        out = chr(65 + r) + out
    return out


def split_header(rows, header_row=1):
    """header_row is 1-based; 0 means the sheet has no header row (columns are named by letter)."""
    width = max((len(r) for r in rows), default=0)
    if header_row and len(rows) >= header_row:
        header = _header_names(list(rows[header_row - 1]) + [None] * (width - len(rows[header_row - 1])))
        body = rows[header_row:]
    else:
        header = [f"Column {col_letter(i)}" for i in range(width)]
        body = rows
    data = [[_fmt(r[i]) if i < len(r) else "" for i in range(len(header))] for r in body]
    return header, data


def preview_rows(path, sheet=None, n=60):
    """The first n raw rows; cheap enough to run on a background thread for the mapping screen."""
    return _table_rows(Path(path), sheet, limit=n)


def detect_header_row(rows, look=10) -> int:
    """Guess which of the first rows holds the column names (title rows above a table are common).
    The header row is the first fairly full row of short, distinct, non-numeric labels."""
    best, best_score = 1, -1
    width = max((sum(v is not None and str(v).strip() != "" for v in r) for r in rows[:look]), default=0)
    for k, r in enumerate(rows[:look], start=1):
        cells = [str(v).strip() for v in r if v is not None and str(v).strip()]
        if not cells or len(cells) < max(1, width // 2):
            continue
        labelish = sum(1 for c in cells if len(c) <= 40 and not re.fullmatch(r"[\d.,:/ -]+", c))
        score = labelish / len(cells) + (len(set(cells)) == len(cells)) * 0.5 + len(cells) / max(width, 1) * 0.5
        if score > best_score + 0.2:
            best, best_score = k, score
    return best


_DATE_RE = re.compile(r"^(\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4})([ T]\d{1,2}:\d{2}.*)?$")


def column_stats(values) -> dict:
    """Fill %, typical content and average length of one column's sample values."""
    vals = [v for v in values if v]
    n = max(len(values), 1)
    stats = {"fill": len(vals) / n, "avg_len": (sum(len(v) for v in vals) / len(vals)) if vals else 0,
             "unique": len(set(vals)) / max(len(vals), 1), "kind": "empty"}
    if not vals:
        return stats
    if sum(bool(_DATE_RE.match(v)) for v in vals) >= 0.8 * len(vals):
        stats["kind"] = "date"
    elif stats["avg_len"] >= 80 or sum(len(v) > 150 for v in vals) >= 0.3 * len(vals):
        stats["kind"] = "long text"
    elif sum(bool(re.fullmatch(r"[A-Za-z]{0,4}[-#]?\d[\d-]{2,}[A-Za-z]{0,3}", v)) for v in vals) >= 0.8 * len(vals):
        stats["kind"] = "ID-like"
    elif sum(bool(re.fullmatch(r"-?[\d.,]+", v)) for v in vals) >= 0.8 * len(vals):
        stats["kind"] = "number"
    else:
        stats["kind"] = "short text"
    return stats


def mapping_warnings(mapping: dict, header, data) -> list[str]:
    """Plain-language checks shown before a run."""
    w = []
    col = {h: i for i, h in enumerate(header)}

    def vals(name):
        return [r[col[name]] for r in data] if name in col else []

    t = mapping.get("Report text")
    if t in col:
        st = column_stats(vals(t))
        if st["kind"] in ("ID-like", "date", "number"):
            w.append(f"“{t}” looks like {st['kind']} values, not report text.")
        elif st["avg_len"] and st["avg_len"] < 25:
            w.append(f"“{t}” holds short entries (about {st['avg_len']:.0f} characters); is it the report?")
        empty = sum(1 for v in vals(t) if not v)
        if empty:
            w.append(f"{empty} of the first {len(data)} rows have no report text and will be skipped.")
    m = mapping.get("MRN")
    if m in col:
        v = vals(m)
        if sum(1 for x in v if not x):
            w.append(f"{sum(1 for x in v if not x)} of the first {len(data)} rows have no MRN.")
        if column_stats(v)["kind"] == "long text":
            w.append(f"“{m}” looks like long text, not an MRN.")
    d = mapping.get("Report date")
    if d in col and column_stats(vals(d))["kind"] not in ("date", "empty"):
        w.append(f"“{d}” does not look like dates.")
    return w


def keep_report(meta: dict, filters: dict | None, dates: bool = True) -> bool:
    """Optional filters chosen on the mapping screen: date range and exam-name words. Date filters need the
    column's date format, so the pipeline applies them after reading (dates=False while streaming)."""
    if not filters:
        return True
    if dates:
        from .dates import DMY, parse_date
        d = date_key_iso(meta.get("Report date", ""))
        lo = parse_date(filters.get("date_from"), DMY)[0] if filters.get("date_from") else ""
        hi = parse_date(filters.get("date_to"), DMY)[0] if filters.get("date_to") else ""
        if lo and (not d or d < lo):
            return False
        if hi and (not d or d > hi[:10]):
            return False
    words = [x.strip().lower() for x in str(filters.get("exam_contains", "")).split(",") if x.strip()]
    if words and not any(x in meta.get("Exam", "").lower() for x in words):
        return False
    return True


def read_table(path, text_col, id_col=None, sheet=None, accession_col=None, date_col=None,
               exam_col=None, also_text=(), carry=(), header_row=1, filters=None, skipped=None):
    """Yield (id, source, text, meta) from a spreadsheet, one report per row, streaming.
    also_text: more text columns searched with the report (each added under its own heading).
    carry: other columns copied unchanged into the export. filters: see keep_report.
    skipped: optional dict that receives counts of rows left out."""
    path = Path(path)
    rows = _iter_rows(path, sheet)
    first = None
    for _ in range(max(header_row, 1)):
        first = next(rows, None)
    if first is None:
        return
    if header_row:
        header = _header_names(first)
        body = rows
        start = header_row + 1
    else:
        from itertools import chain
        header = [f"Column {col_letter(i)}" for i in range(len(first))]
        body = chain([first], rows)
        start = 1

    def where(col):
        return header.index(col) if col and col in header else None
    idx = {"MRN": where(id_col), "Accession": where(accession_col), "Report date": where(date_col),
           "Exam": where(exam_col)}
    ti = where(text_col)
    if ti is None:
        raise ValueError(f"Column '{text_col}' not found in the spreadsheet.")
    extra = [(c, where(c)) for c in also_text if where(c) is not None and c != text_col]
    keep = [(c, where(c)) for c in carry if where(c) is not None]
    if skipped is not None:
        skipped.setdefault("empty", 0)
        skipped.setdefault("filtered", 0)

    def cell(r, i):
        return _fmt(r[i]) if i is not None and i < len(r) else ""

    for n, r in enumerate(body, start=start):
        main = r[ti] if ti < len(r) else None
        main = "" if main is None else str(main)
        parts = [main] if main.strip() else []
        for c, i in extra:
            v = r[i] if i < len(r) else None
            if v is not None and str(v).strip():
                parts.append(f"{c.upper()}:\n{v}")
        if not parts:
            if skipped is not None:
                skipped["empty"] += 1
            continue
        meta = {k: cell(r, i) for k, i in idx.items() if i is not None}
        if not keep_report(meta, filters, dates=False):
            if skipped is not None:
                skipped["filtered"] += 1
            continue
        for c, i in keep:
            meta.setdefault(c, cell(r, i))
        rid = meta.get("MRN") or f"row {n}"
        yield rid, f"{path.name} row {n}", "\n\n".join(parts), meta
