"""Remove direct identifiers from report text for sharing (the MRN column is kept, as requested).

Rule-based and offline. It catches the common patterns (titled names, labelled names, dates, phone numbers,
e-mail addresses, postcodes, long ID numbers) but cannot guarantee that every identifier is gone, so a
de-identified export still needs a human check before it leaves the hospital.
"""
from __future__ import annotations

import re
from bisect import bisect_right

_MONTH = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|" \
         r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_NAME = r"[A-Z][a-zA-Z'\-]+(?:\s+[A-Z][a-zA-Z'\-]+){0,2}"
RULES = [
    ("[EMAIL]", re.compile(r"\b[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+\b")),
    ("[URL]", re.compile(r"\bhttps?://\S+|\bwww\.\S+", re.I)),
    ("[NAME]", re.compile(r"\b(?:Dr|Mr|Mrs|Ms|Miss|Prof|Sr|Nurse)\.?\s+(?P<x>" + _NAME + ")")),
    ("[NAME]", re.compile(r"(?i:\b(?:patient name|patient|name|reported by|dictated by|verified by|signed by|"
                          r"referrer|referring (?:doctor|clinician)|consultant|radiologist)\s*:\s*)(?P<x>" + _NAME + ")")),
    ("[DATE]", re.compile(r"\b\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}\b|\b\d{4}[/.\-]\d{1,2}[/.\-]\d{1,2}\b")),
    ("[DATE]", re.compile(r"\b\d{1,2}(?:st|nd|rd|th)?\s+" + _MONTH + r"\.?,?\s+\d{2,4}\b|\b" + _MONTH
                          + r"\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}\b", re.I)),
    ("[PHONE]", re.compile(r"(?<!\w)(?:\+\d{1,3}[\s\-]?)?(?:\(\d{2,5}\)[\s\-]?)?\d{3,5}[\s\-]\d{3,6}(?:[\s\-]\d{3,4})?(?!\w)")),
    ("[POSTCODE]", re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}\b")),
    ("[ID]", re.compile(r"(?<![\w.])\d{7,}(?!\w|\.\d)")),
]


def deidentify(text: str):
    """Returns (clean_text, mapper) where mapper(pos) maps an original position to the clean text,
    or None inside a removed span (so highlights on removed text are dropped)."""
    spans = []
    for label, rx in RULES:
        for m in rx.finditer(text or ""):
            g = "x" if "x" in rx.groupindex else 0
            a0, b0 = m.start(g), m.end(g)
            if b0 > a0 and not any(a < b0 and a0 < b for a, b, _ in spans):
                spans.append((a0, b0, label))
    spans.sort()
    out, pos = [], 0
    starts, shifts = [], []
    shift = 0
    for a, b, label in spans:
        out.append(text[pos:a])
        out.append(label)
        shift += len(label) - (b - a)
        starts.append(b)
        shifts.append(shift)
        pos = b
    out.append((text or "")[pos:])
    clean = "".join(out)

    def mapper(p):
        for a, b, _l in spans:
            if a <= p < b:
                return None
        k = bisect_right(starts, p) - 1
        return p + (shifts[k] if k >= 0 else 0)
    return clean, mapper


def deidentify_result(r):
    """A copy of a Result whose text, sentences and hit positions are de-identified."""
    import copy
    clean, mp = deidentify(r.text)
    new = copy.copy(r)
    new.text = clean
    hits = []
    for h in r.hits:
        a, b = mp(h.start), mp(h.end - 1)
        if a is None or b is None:
            continue
        h2 = copy.copy(h)
        h2.start, h2.end = a, b + 1
        h2.sentence = deidentify(h.sentence)[0]
        hits.append(h2)
    new.hits = hits
    return new
