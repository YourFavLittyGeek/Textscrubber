"""Report dates: one explicit reading per column, never a silent guess.

04/03/2026 is 4 March in most of the world and April 3 in the US. Earlier versions assumed day-first for every
cell, and read 03/15/2026 month-first because day-first was impossible, so one column could be read two ways.
Now the order is chosen once per column, either set by the user or detected from the column itself
(a value such as 15/03/2026 proves day-first). If the column gives no evidence, or contradicting evidence,
ambiguous dates stay unparsed and are flagged instead of being guessed.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

DMY, MDY, AUTO = "day-first", "month-first", "auto"
OK, SERIAL, AMBIGUOUS, INVALID, MISSING = ("ok", "ok (Excel serial number)", "ambiguous (choose the date format)",
                                         "invalid", "missing")

_TIME = r"(?:[ T,]+(\d{1,2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?(\s*(?:Z|UTC|GMT|[+-]\d{2}:?\d{2}))?)?"
_ISO = re.compile(r"^\s*(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})" + _TIME + r"\s*$", re.I)
_NUM = re.compile(r"^\s*(\d{1,2})[-/.](\d{1,2})[-/.](\d{2}|\d{4})" + _TIME + r"\s*$", re.I)
_SERIAL = re.compile(r"^\s*(\d{5})(?:\.0+)?\s*$")
_EXCEL_EPOCH = date(1899, 12, 30)


def _build(y, m, d, hh=None, mm=None, ss=None, tz=None):
    """ISO date (plus HH:MM when a non-midnight time is given), or None when any field is impossible:
    month/day by the calendar (leap years included), hour 0-23, minute 0-59, second 0-59.
    A time-zone suffix is checked (offset up to ±14:00) but not converted: the date is the one written in the
    report. Seconds are validated and then dropped (follow-up works in days)."""
    try:
        out = date(y, m, d).isoformat()
    except ValueError:
        return None
    if hh is None:
        return out
    h, mi, se = int(hh), int(mm), int(ss or 0)
    if not (0 <= h <= 23 and 0 <= mi <= 59 and 0 <= se <= 59):
        return None
    if tz:
        t = tz.strip().upper()
        if t not in ("Z", "UTC", "GMT"):
            oh, om = int(t[1:3]), int(t[-2:])
            if oh > 14 or om > 59:
                return None
    if h or mi or se:
        out += f" {h:02d}:{mi:02d}"
    return out


def _year(y: str) -> int:
    y4 = int(y)
    return y4 if len(y) == 4 else (2000 + y4 if y4 < 50 else 1900 + y4)


def parse_date(raw, order=AUTO):
    """Return (ISO date or "", status). order: DMY, MDY or AUTO (AUTO only accepts unambiguous values)."""
    s = str(raw or "").strip()
    if not s:
        return "", MISSING
    m = _ISO.match(s)
    if m:
        iso = _build(int(m[1]), int(m[2]), int(m[3]), m[4], m[5], m[6], m[7])
        return (iso, OK) if iso else ("", INVALID)
    m = _SERIAL.match(s)
    if m and 20000 <= int(m[1]) <= 80000:          # 1954-2119: a date column exported as a number
        return (_EXCEL_EPOCH + timedelta(days=int(m[1]))).isoformat(), SERIAL
    m = _NUM.match(s)
    if not m:
        return "", INVALID
    a, b, y = int(m[1]), int(m[2]), _year(m[3])
    if m[4] is not None and _build(2000, 1, 1, m[4], m[5], m[6], m[7]) is None:
        return "", INVALID                           # impossible time, whatever the date order
    if a > 12 and b > 12:
        return "", INVALID
    if a > 12 or b > 12 or a == b:
        day, month = (a, b) if a > 12 or (a == b) else (b, a)
        if order == MDY and a > 12 or order == DMY and b > 12:
            return "", INVALID                       # contradicts the chosen format
    elif order == DMY:
        day, month = a, b
    elif order == MDY:
        day, month = b, a
    else:
        return "", AMBIGUOUS
    iso = _build(y, month, day, m[4], m[5], m[6], m[7])
    return (iso, OK) if iso else ("", INVALID)


def detect_order(values):
    """Evidence from a whole column: DMY, MDY, None (no evidence) or 'conflict' (both kinds present)."""
    dmy = mdy = 0
    for v in values:
        m = _NUM.match(str(v or ""))
        if m:
            a, b = int(m[1]), int(m[2])
            dmy += a > 12 >= b
            mdy += b > 12 >= a
    if dmy and mdy:
        return "conflict"
    return DMY if dmy else MDY if mdy else None


def normalize_report_dates(reports, order=AUTO, column="Report date"):
    """Rewrite each report's date as ISO (the original text is kept in '<column> (as written)' when it differs)
    and add a 'Date status' to every report that has a date column. Returns a summary dict for Run info."""
    reports = list(reports)
    raw = [(r[3] if len(r) > 3 else {}).get(column, None) for r in reports]
    if all(v is None for v in raw):
        return reports, {}
    detected = detect_order(raw) if order == AUTO else None
    use = order if order != AUTO else (detected if detected in (DMY, MDY) else AUTO)
    counts = {}
    out = []
    for rep, v in zip(reports, raw):
        meta = dict(rep[3]) if len(rep) > 3 else {}
        iso, status = parse_date(v, use)
        if detected == "conflict" and iso:
            status = "ok, but the column mixes day-first and month-first dates (check)"
        counts[status] = counts.get(status, 0) + 1
        if iso and iso != str(v or "").strip():
            meta[f"{column} (as written)"] = str(v)
        if v is not None:
            meta[column] = iso if iso else str(v or "")
            meta["Date status"] = status
        out.append((rep[0], rep[1], rep[2], meta))
    summary = {"Date format": order if order != AUTO else
               f"auto → {use}" if use != AUTO else
               ("auto: column has both day-first and month-first dates; ambiguous ones not read"
                if detected == "conflict" else "auto: no evidence in the column; ambiguous dates not read"),
               "Dates": ", ".join(f"{n} {k}" for k, n in sorted(counts.items()))}
    return out, summary


def date_key(v) -> str:
    """Sortable ISO form of a date for ordering and filters; "" when it cannot be read without guessing."""
    iso, _status = parse_date(v, AUTO)
    return iso
