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
    ("[DOB]", re.compile(r"(?i:\b(?:d\.?o\.?b\.?|date of birth|born(?: on)?)\s*[:\-]?\s*)(?P<x>"
                         r"\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}|\d{4}[/.\-]\d{1,2}[/.\-]\d{1,2}|\d{1,2}(?:st|nd|rd|th)?\s+"
                         r"[A-Za-z]{3,9}\.?,?\s+\d{2,4}|[A-Za-z]{3,9}\.?\s+\d{1,2},?\s+\d{4})")),
    # 1.8.8 F8: labelled record numbers. Strong labels (MRN, M.R.N., medical record / hospital / NHS number,
    # patient ID, accession, study ID) take any value with a digit, also 2 digits, dotted, hyphenated or spaced
    # ("MRN 123.456.789", "MRN 4 5 2 1", "MRN4521"); the weak labels 'ID' / 'Acc' need 3+ characters, so that
    # "(ID) 3 mm" (inner diameter) is never touched.
    ("[ID]", re.compile(r"(?i:(?<![a-z])(?:m\.?r\.?n\.?|medical record (?:number|no\.?)|hospital (?:number|no\.?)|"
                        r"nhs (?:number|no\.?)|patient id|accession(?: (?:number|no\.?))?|study id)(?![a-z])\.?\s*"
                        r"(?:#|no\.?|:)?\s*)"
                        r"(?P<x>(?=[A-Za-z]{0,4}[.\-/]?\d)[A-Za-z0-9](?:[A-Za-z0-9]|[.\-/](?=[A-Za-z0-9])|[ \t](?=\d))*)")),
    ("[ID]", re.compile(r"(?i:\b(?:acc|id)\b\.?\s*(?:#|no\.?|:)?\s*)"
                        r"(?P<x>(?=[A-Za-z0-9\-]*\d)[A-Za-z0-9][A-Za-z0-9\-]{2,})")),
    ("[ADDRESS]", re.compile(r"\b\d{1,5}\s+(?:[A-Z][a-z]+\s+){1,3}(?:Street|St|Road|Rd|Avenue|Ave|Lane|Ln|Boulevard|"
                             r"Blvd|Court|Ct|Way|Place|Pl|Terrace|Close|Crescent|Drive|Highway|Hwy)\b\.?"
                             r"(?:,\s*[A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})?")),
    ("[ADDRESS]", re.compile(r"(?i:\bp\.?\s?o\.?\s+box\s+)(?P<x>\d+[A-Za-z]?)")),
    ("[ZIP]", re.compile(r"\b[A-Z]{2}\s+\d{5}(?:-\d{4})?\b|(?i:\bzip(?: code)?\s*:?\s*)\d{5}(?:-\d{4})?\b")),
    ("[NAME]", re.compile(r"\b(?:Dr|Mr|Mrs|Ms|Miss|Prof|Sr|Nurse)\.?\s+(?P<x>" + _NAME + ")")),
    ("[NAME]", re.compile(r"(?i:\b(?:patient name|patient|name|reported by|dictated by|verified by|signed by|"
                          r"referrer|referring (?:doctor|clinician)|consultant|radiologist)\s*:\s*)(?P<x>" + _NAME + ")")),
    ("[DATE]", re.compile(r"\b\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}\b|\b\d{4}[/.\-]\d{1,2}[/.\-]\d{1,2}\b")),
    ("[DATE]", re.compile(r"\b\d{1,2}(?:st|nd|rd|th)?\s+" + _MONTH + r"\.?,?\s+\d{2,4}\b|\b" + _MONTH
                          + r"\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}\b", re.I)),
    # 1.8.8 F10: a phone number needs a label (tel, phone, mobile, fax, pager, bleep, ext), an international
    # '+', a bracketed area code, a leading trunk 0 with 9+ digits, or the 3-3-4 grouping; plain number pairs such
    # as "Matrix 512 512" or "Slices 1500 2000" are kept.
    ("[PHONE]", re.compile(r"(?i:\b(?:tel(?:ephone)?|phone|ph|mobile|mob|cell|fax|pager|bleep|ext(?:ension)?)\.?\s*"
                           r"(?:no\.?|number|#)?\s*[:\-]?\s*)(?P<x>\+?[\d(][\d \t().\-]{2,}\d)")),
    ("[PHONE]", re.compile(r"(?<![\w+])\+\d{1,3}(?:[ \t.\-]?\(?\d{1,5}\)?){2,5}(?!\w)")),
    ("[PHONE]", re.compile(r"(?<!\w)\(\d{2,5}\)[ \t\-]?\d{3,4}[ \t.\-]?\d{3,4}(?!\w)")),
    ("[PHONE]", re.compile(r"(?<![\w.])0\d{2,4}[ \t.\-]\d{3,4}[ \t.\-]?\d{3,4}(?![\w])")),
    ("[PHONE]", re.compile(r"(?<![\w.])\d{3}[ \t.\-]\d{3}[ \t.\-]\d{4}(?![\w])")),
    ("[POSTCODE]", re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}\b")),
    ("[ID]", re.compile(r"(?<![\w.])\d{7,}(?!\w|\.\d)")),
    ("[ID]", re.compile(r"(?<![\w.])\d{3}[.\-]\d{3}[.\-]\d{3}(?![\w])")),        # 123.456.789 / 123-456-789
]
RULESET_VERSION = "1.8.8-1"


DATE_LABELS = ("[DATE]",)


def _known_rx(known):
    """Exact identifiers known from the record itself (its MRN, accession, file name, name fields), matched as
    whole tokens, case-insensitive; numbers also without leading zeros."""
    alts = []
    for v in known or ():
        v = str(v or "").strip()
        if len(v) < 3:
            continue
        alts.append(re.escape(v))
        if v.isdigit() and v.lstrip("0") != v and len(v.lstrip("0")) >= 3:
            alts.append(re.escape(v.lstrip("0")))
        if " " in v:                                  # a full name: each part of 3+ letters as well
            alts += [re.escape(w) for w in v.split() if len(w) >= 3 and w.isalpha()]
    if not alts:
        return None
    return re.compile(r"(?<![\w])0*(?:" + "|".join(sorted(set(alts), key=len, reverse=True)) + r")(?![\w])", re.I)


def deidentify(text: str, *, keep_dates=False, known=(), known_names=()):
    """Returns (clean_text, mapper) where mapper(pos) maps an original position to the clean text,
    or None inside a removed span (so highlights on removed text are dropped).
    keep_dates: leave dates in the text (a dated longitudinal review needs them); dates of birth are still removed.
    known / known_names: identifiers and names recorded with this report, removed wherever they occur."""
    spans = []
    rules = list(RULES)
    for label, vals in (("[NAME]", known_names), ("[ID]", known)):
        rx = _known_rx(vals)
        if rx is not None:
            rules.insert(2, (label, rx))   # after e-mail and URL (1.8.8 F8): a whole address goes, not a part
    for label, rx in rules:
        if keep_dates and label in DATE_LABELS:
            continue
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


# --------------------------------------------------------------------------- #
# Privacy review: what an automated check can still see (for a HUMAN to inspect; nothing is certified)
# --------------------------------------------------------------------------- #
_MEDICAL_CAPS = set("""
the a an no there this these that findings impression conclusion history clinical indication technique comparison
report addendum mri ct cta mra mrv pet spect xr us dwi adc swi gre flair t1 t2 tof contrast gadolinium left right
bilateral middle anterior posterior inferior superior cerebral cerebellar artery arteries vein sinus circle willis
internal external carotid vertebral basilar communicating ica mca aca pca pcomm acomm sylvian fissure lobe frontal
parietal temporal occipital insula thalamus pons midbrain medulla corpus callosum basal ganglia white matter grey gray
ventricle ventricles lateral third fourth septum pellucidum siderosis superficial cortical microbleed microbleeds
amyloid angiopathy related inflammation aneurysm aneurysms stenosis occlusion dissection haemorrhage hemorrhage
subarachnoid subdural extradural intracerebral infarct infarction ischaemia ischemia stroke tia normal stable
unchanged new increased decreased interval follow up recommend recommended correlation clinical dr mr mrs ms prof
please see note signed verified reported dictated department radiology neuroradiology hospital university
january february march april may june july august september october november december monday tuesday wednesday
thursday friday saturday sunday segment segments m1 m2 m3 a1 a2 p1 p2 c1 c2 c3 c4 c5 c6 c7 boston criteria modified
edinburgh fazekas grade score""".split())
_CAPS = re.compile(r"\b[A-Z][a-z'\-]{1,}(?:\s+[A-Z][a-z'\-]{1,}){1,2}\b")
_FLAGS = [
    ("possible name", None),
    ("number of 5+ digits", re.compile(r"(?<![\w.])\d{5,}(?!\w|\.\d)")),
    ("date", re.compile(r"\b\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}\b|\b\d{4}[/.\-]\d{1,2}[/.\-]\d{1,2}\b|\b\d{1,2}\s+"
                        r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{4}\b", re.I)),
    ("age 90 or over", re.compile(r"\b(?:9\d|1[0-2]\d)[\s\-]*(?:years?|yrs?|y/?o|year-old)\b", re.I)),
    ("e-mail or web address", re.compile(r"[\w.+\-]*@[\w.\-]*|\bhttps?://\S*|\bwww\.\S*", re.I)),
    ("spaced or dotted digit sequence", re.compile(r"(?<![\w.])\d{2,4}(?:[ .]\d{2,4}){2,}(?![\w])")),
    ("street-like address", re.compile(r"\b\d{1,5}\s+[A-Z][a-z]+\s+(?:[A-Z][a-z]+\s+)?(?:Street|St|Road|Rd|Avenue|"
                                       r"Ave|Lane|Ln|Drive|Way|Close|Court)\b")),
]


def privacy_spans(text):
    """Possible identifiers still present in text: [(category, start, end)], sorted, overlaps merged into the
    first. A FLAG for human review, not a verdict: it misses identifiers it has no pattern for and flags
    harmless words."""
    out = []
    t = text or ""
    for m in _CAPS.finditer(t):
        words = m.group(0).split()
        if all(w.lower().strip("'-") in _MEDICAL_CAPS for w in words):
            continue
        if any(w.lower() in _MEDICAL_CAPS for w in words[:1]) and len(words) == 2 and words[1].lower() in _MEDICAL_CAPS:
            continue
        out.append(("possible name", m.start(), m.end()))
    for cat, rx in _FLAGS[1:]:
        for m in rx.finditer(t):
            out.append((cat, m.start(), m.end()))
    out.sort(key=lambda x: (x[1], -x[2]))
    merged = []
    for c, a, b in out:
        if merged and a < merged[-1][2]:
            continue
        merged.append((c, a, b))
    return merged


def privacy_scan(text):
    """[(category, snippet)] for every flagged passage (see privacy_spans)."""
    t = text or ""
    return [(c, _snip(t, a, b)) for c, a, b in privacy_spans(t)]


def _snip(t, a, b, pad=30):
    return ("…" if a > pad else "") + t[max(0, a - pad):b + pad].replace("\n", " ") + ("…" if b + pad < len(t) else "")


def known_identifiers(r):
    """(ids, names) recorded with a report that may also appear in its text: MRN, accession, a file name that
    contains digits, ID-like metadata columns; and every metadata column whose name says it holds a name."""
    import os
    ids, names = [r.meta.get("MRN"), r.meta.get("Accession")], []
    src = str(getattr(r, "source", "") or "")
    if src:
        stem = os.path.splitext(os.path.basename(src.split("#")[0]))[0]
        ids += [stem] if len(stem) >= 4 and any(ch.isdigit() for ch in stem) else []
    for k, v in r.meta.items():
        kl = str(k).lower()
        if "name" in kl and "exam" not in kl and "study" not in kl and "profile" not in kl:
            names.append(v)
        elif kl in ("patient id", "nhs number", "hospital number", "study id"):
            ids.append(v)
    return [str(v) for v in ids if v], [str(v) for v in names if v]


def deidentify_for_review(text, r):
    """De-identification used in reviewer workbooks: rules + this report's own identifiers, dates KEPT (the
    reviewer needs the chronology; dates of birth are removed). Returns the clean text."""
    ids, names = known_identifiers(r)
    return deidentify(text, keep_dates=True, known=ids, known_names=names)[0]
