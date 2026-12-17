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
    new.measure_evidence = [dict(e, Sentence=deidentify(e.get("Sentence", ""))[0]) for e in r.measure_evidence]
    return new


# --------------------------------------------------------------------------- #
# Pseudonymisation (opt-in): identifiers replaced by codes, the link kept in a SEPARATE key file
# --------------------------------------------------------------------------- #
PSEUDO_FIELDS = (("MRN", "P"), ("Accession", "A"))


def pseudonymize_results(results, removed=None):
    """Copies of the results (and of the removed-duplicate rows) whose MRN and Accession are replaced by codes
    (P000001, A000001), the same code for the same identifier everywhere. A missing identifier stays missing,
    so patients without an MRN are still never merged. Returns (results, removed, key_rows); key_rows link
    each code to the original value and must be stored apart from the shared workbook. Report text is not
    changed here (use deidentify for that)."""
    import copy
    from .research import norm_id
    codes = {f: {} for f, _p in PSEUDO_FIELDS}

    def code(field, value):
        raw = str(value or "").strip()
        if not raw:
            return value
        k = norm_id(raw)
        table = codes[field]
        if k not in table:
            prefix = dict(PSEUDO_FIELDS)[field]
            table[k] = (f"{prefix}{len(table) + 1:06d}", raw)
        return table[k][0]

    def meta(m):
        m = dict(m)
        for f, _p in PSEUDO_FIELDS:
            if f in m:
                m[f] = code(f, m[f])
        return m

    out = []
    for r in results:
        n = copy.copy(r)
        n.meta = meta(r.meta)
        if r.report_id and r.report_id == str(r.meta.get("MRN") or ""):
            n.report_id = n.meta["MRN"]
        out.append(n)
    rem = [(src, meta(m), why, kept) for src, m, why, kept in (removed or [])]
    key_rows = [{"Identifier": f, "Code": c, "Original value": raw}
                for f, table in codes.items() for c, raw in table.values()]
    return out, rem, key_rows


def privacy_check(results, *, include_text, deid, pseudonymized, kept_columns=()):
    """Plain statements of which identifying data the workbook contains, for the Run info sheet."""
    has = lambda f: any(str(r.meta.get(f) or "").strip() for r in results)
    rows = [("MRN", "pseudonymised (codes; key saved separately)" if pseudonymized and has("MRN")
             else "included" if has("MRN") else "not present"),
            ("Accession", "pseudonymised" if pseudonymized and has("Accession")
             else "included" if has("Accession") else "not present"),
            ("Report text", "not included" if not include_text else
             "included, de-identified by rules (check before sharing)" if deid else "included as written"),
            ("Evidence sentences", "de-identified by rules" if deid else "included as written"),
            ("Report dates", "included" if has("Report date") else "not present")]
    if kept_columns:
        rows.append(("Extra columns kept", ", ".join(kept_columns) + " (not checked; may hold identifiers)"))
    rows.append(("Note", "Rule-based de-identification cannot find every identifier. This workbook is not "
                         "certified anonymous; check it before sharing."))
    return rows
