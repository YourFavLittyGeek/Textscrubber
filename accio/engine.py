"""Accio matching engine.

Finds concepts (groups of synonymous keywords) in free-text reports, checks the
context of each hit (negated, uncertain, historical, clinical-history section)
and turns the evidence into a weighted score and a three-level classification.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

# --------------------------------------------------------------------------- #
# Context cues
# --------------------------------------------------------------------------- #
NEG_PRE = [
    r"no", r"not", r"without", r"negative for", r"absence of", r"absent",
    r"free of", r"no evidence of", r"no sign of", r"no signs of", r"rule out",
    r"ruled out", r"r/o", r"denies", r"never", r"neither", r"nor", r"exclude[sd]?",
    r"resolution of", r"unremarkable for",
]
NEG_POST = [
    r"(?:is|are|was|were)?\s*not (?:seen|identified|present|demonstrated|visualized|evident|noted|detected)",
    r"negative", r"none", r"not present",
    r"(?:is|are|was|were)? ?absent", r"(?:has|have) resolved", r"(?:is|are|was|were)? ?ruled out",
    r"(?:is|are|was|were)? ?excluded",
]
# Graded certainty: "likely/probable" hedges are weaker than "possible/cannot exclude"
PROBABLE = [r"likely", r"most likely", r"probable", r"probably", r"presumed", r"presumably",
            r"compatible with", r"favou?r(?:s|ed)?"]
UNCERTAIN = [
    r"possible", r"possibly", r"questionable", r"unlikely",
    r"cannot (?:be )?exclude[d]?", r"can ?not (?:be )?(?:excluded|ruled out)", r"suspicious for",
    r"suspected", r"suggestive of", r"may represent", r"might represent", r"could represent",
    r"concern for", r"differential", r"versus", r"vs\.?", r"equivocal", r"\?",
]
HISTORICAL = [
    r"prior", r"previous", r"previously", r"history of", r"known", r"old", r"remote",
    r"since", r"compared (?:to|with)", r"interval",
]
# Look like negation but are not ("no change in the edema", "not only ...")
PSEUDO_NEG = [r"no (?:significant |interval |appreciable )?change", r"not only", r"no increase", r"no decrease",
              r"not changed", r"without (?:significant )?change", r"no new", r"no further", r"not significantly changed"]
# The finding belongs to someone else (family history)
EXPERIENCER = [r"family history", r"(?:his|her|the patient'?s)? ?(?:father|mother|brother|sister|sibling|son|daughter|"
               r"parent|grandfather|grandmother|uncle|aunt|cousin)s?"]
# words that break a negation scope ("no bleed but edema is present")
SCOPE_BREAK = r"\b(?:but|however|although|though|except|whereas|yet|aside from|apart from)\b|[;:]"

SECTION_RE = re.compile(
    r"^[ \t]*(?P<name>clinical (?:history|indication|information|details)|history|indications?|"
    r"reason for (?:exam|study|examination)|technique|comparison|findings?|report|impressions?|"
    r"conclusions?|opinion|summary|diagnosis|recommendations?)[ \t]*(?:[:\-]|$)",
    re.IGNORECASE | re.MULTILINE,
)
SECTION_KIND = {
    "clinical": "history", "history": "history", "indication": "history", "reason": "history",
    "technique": "other", "comparison": "other",
    "finding": "findings", "report": "findings",
    "impression": "impression", "conclusion": "impression", "opinion": "impression",
    "summary": "impression", "diagnosis": "impression", "recommendation": "impression",
}

# Weight multipliers
F_NEGATED = 0.0
F_UNCERTAIN = 0.5
F_PROBABLE = 0.75
F_HISTORY_SECTION = 0.5
F_HISTORICAL = 0.75


def _cue_regex(cues):
    return re.compile(r"(?<![\w])(?:" + "|".join(cues) + r")(?![\w])", re.IGNORECASE)


NEG_PRE_RE = _cue_regex(NEG_PRE)
NEG_POST_RE = re.compile(r"^\W{0,3}(?:\w+\W+){0,3}?(?:" + "|".join(NEG_POST) + r")", re.IGNORECASE)
UNCERTAIN_RE = re.compile(r"(?:(?<![\w])(?:" + "|".join(UNCERTAIN[:-1]) + r")(?![\w]))|\?", re.IGNORECASE)
PROBABLE_RE = _cue_regex(PROBABLE)
PSEUDO_RE = _cue_regex(PSEUDO_NEG)
EXPERIENCER_RE = _cue_regex(EXPERIENCER)
HIST_RE = _cue_regex(HISTORICAL)
SCOPE_RE = re.compile(SCOPE_BREAK, re.IGNORECASE)


# --------------------------------------------------------------------------- #
# Profile
# --------------------------------------------------------------------------- #
@dataclass
class Concept:
    name: str
    weight: float
    terms: list[str]
    patterns: list[re.Pattern] = field(default_factory=list, repr=False)

    def compile(self):
        self.patterns = [term_to_regex(t) for t in self.terms if t.strip()]


def term_to_regex(term: str) -> re.Pattern:
    """'microhemorrhage*' -> matches microhemorrhage, microhemorrhages ...
    Spaces also match hyphens / several spaces. All-caps short acronyms are
    case-sensitive so that 'CAA' does not match inside ordinary words."""
    term = term.strip()
    caps = sum(ch.isupper() for ch in term)
    is_acronym = " " not in term and len(term.replace("-", "")) <= 6 and caps >= 2 and caps >= len(term) // 2
    parts = []
    for ch in term:
        if ch == "*":
            parts.append(r"[\w\-]*")
        elif ch == " ":
            parts.append(r"[\s\-]+")
        else:
            parts.append(re.escape(ch))
    flags = 0 if is_acronym else re.IGNORECASE
    return re.compile(r"(?<![\w])" + "".join(parts) + r"(?![\w])", flags)


@dataclass
class Profile:
    name: str
    description: str = ""
    likely_threshold: float = 5
    possible_threshold: float = 2
    impression_bonus: float = 1.5
    concepts: list[Concept] = field(default_factory=list)
    # list of groups; requirement is met when ALL concepts of ANY group are present
    required_groups: list[list[str]] = field(default_factory=list)
    any_re: re.Pattern | None = field(default=None, repr=False, compare=False)

    @classmethod
    def load(cls, path: str | Path) -> "Profile":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls.from_dict(data)

    @classmethod
    def from_dict(cls, d: dict) -> "Profile":
        p = cls(
            name=d.get("name", "Unnamed"),
            description=d.get("description", ""),
            likely_threshold=float(d.get("likely_threshold", 5)),
            possible_threshold=float(d.get("possible_threshold", 2)),
            impression_bonus=float(d.get("impression_bonus", 1.5)),
            concepts=[Concept(c["name"], float(c.get("weight", 1)), list(c.get("terms", [])))
                      for c in d.get("concepts", [])],
            required_groups=[list(g) for g in d.get("required_groups", [])],
        )
        for c in p.concepts:
            c.compile()
        pats = [pt for c in p.concepts for pt in c.patterns]
        # one combined case-insensitive search used only as a quick "anything here?" pre-filter
        p.any_re = re.compile("|".join(f"(?:{pt.pattern})" for pt in pats), re.IGNORECASE) if pats else None
        return p

    def to_dict(self) -> dict:
        return {
            "name": self.name, "description": self.description,
            "likely_threshold": self.likely_threshold, "possible_threshold": self.possible_threshold,
            "impression_bonus": self.impression_bonus,
            "concepts": [{"name": c.name, "weight": c.weight, "terms": c.terms} for c in self.concepts],
            "required_groups": self.required_groups,
        }

    def save(self, path: str | Path):
        Path(path).write_text(json.dumps(self.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")


# --------------------------------------------------------------------------- #
# Analysis
# --------------------------------------------------------------------------- #
@dataclass
class Hit:
    concept: str
    term: str
    start: int
    end: int
    sentence: str
    section: str
    negated: bool = False
    uncertain: bool = False
    historical: bool = False
    contribution: float = 0.0
    probable: bool = False
    other_person: bool = False

    @property
    def status(self) -> str:
        if self.negated:
            return "negated"
        if self.other_person:
            return "family / other person"
        flags = [n for n, v in (("uncertain", self.uncertain), ("probable", self.probable),
                                ("historical", self.historical)) if v]
        if self.section == "history":
            flags.append("clinical history")
        return ", ".join(flags) or "affirmed"


@dataclass
class Result:
    report_id: str
    source: str
    text: str
    score: float
    classification: str
    requirement_met: bool
    found: dict[str, float]          # concept -> contribution
    hits: list[Hit]
    meta: dict = field(default_factory=dict)   # MRN, Accession, Report date ...


def _sections(text: str):
    """Return list of (start, end, kind)."""
    marks = []
    for m in SECTION_RE.finditer(text):
        key = m.group("name").lower().split()[0]
        kind = next((v for k, v in SECTION_KIND.items() if key.startswith(k)), "findings")
        marks.append((m.start(), kind))
    if not marks:
        return [(0, len(text), "findings")]
    out = []
    if marks[0][0] > 0:
        out.append((0, marks[0][0], "findings"))
    for i, (s, kind) in enumerate(marks):
        e = marks[i + 1][0] if i + 1 < len(marks) else len(text)
        out.append((s, e, kind))
    return out


SENT_RE = re.compile(r"[^.\n!]+(?:[.!](?!\d)|\n|$)")


def _sentences(text: str):
    for m in SENT_RE.finditer(text):
        if m.group().strip():
            yield m.start(), m.end()


def _context(sentence: str, rel_start: int, rel_end: int):
    """Return (negated, uncertain, probable, historical, other_person) for one mention."""
    before = sentence[:rel_start]
    after = sentence[rel_end:]
    breaks = list(SCOPE_RE.finditer(before))
    if breaks:
        before = before[breaks[-1].end():]
    b = SCOPE_RE.search(after)
    after_scope = after[: b.start()] if b else after
    # "Microbleeds: negative" — a colon right after the term introduces its value
    after_val = after[:40] if after.lstrip().startswith(":") else after_scope
    win = before[-80:]

    # pseudo-negations are removed before looking for negation cues
    pm = PSEUDO_RE.search(win)
    pseudo = bool(pm) and not pm.group().lower().startswith("not only")   # "no change" implies a prior finding
    neg_win = PSEUDO_RE.sub(" ", win)
    negated = bool(NEG_PRE_RE.search(neg_win)) or bool(NEG_POST_RE.search(after_val[:60]))
    uncertain = bool(UNCERTAIN_RE.search(win)) or bool(UNCERTAIN_RE.search(after_scope[:40]))
    probable = (not uncertain) and (bool(PROBABLE_RE.search(win)) or bool(PROBABLE_RE.search(after_scope[:30])))
    historical = pseudo or bool(HIST_RE.search(before[-60:])) or bool(
        re.search(r"(?:has|have) resolved|unchanged|stable", after_scope[:50], re.I))
    other = bool(EXPERIENCER_RE.search(sentence[:rel_start]))
    # "cannot exclude X" is uncertainty, not negation
    if negated and re.search(r"can ?not (?:be )?(?:exclude|rule)|cannot exclude|not excluded", sentence, re.I):
        negated, uncertain = False, True
    return negated, uncertain, probable, historical, other


def analyze(text: str, profile: Profile, report_id: str = "", source: str = "", meta: dict | None = None) -> Result:
    text = text or ""
    sections = _sections(text)

    def section_of(pos):
        for s, e, k in sections:
            if s <= pos < e:
                return k
        return "findings"

    hits: list[Hit] = []
    if profile.any_re is not None and not profile.any_re.search(text):
        return Result(report_id, source, text, 0, "Unlikely", not profile.required_groups, {}, [], dict(meta or {}))
    for s_start, s_end in _sentences(text):
        sentence = text[s_start:s_end]
        for concept in profile.concepts:
            for pat in concept.patterns:
                for m in pat.finditer(sentence):
                    neg, unc, prob, hist, other = _context(sentence, m.start(), m.end())
                    sec = section_of(s_start + m.start())
                    h = Hit(concept.name, m.group(), s_start + m.start(), s_start + m.end(),
                            sentence.strip(), sec, neg, unc, hist, probable=prob, other_person=other)
                    f = 1.0
                    if neg or other:
                        f = F_NEGATED
                    else:
                        if unc:
                            f *= F_UNCERTAIN
                        if prob:
                            f *= F_PROBABLE
                        if hist:
                            f *= F_HISTORICAL
                        if sec == "history":
                            f *= F_HISTORY_SECTION
                        if sec == "impression":
                            f *= profile.impression_bonus
                    h.contribution = round(concept.weight * f, 2)
                    hits.append(h)

    # a hit inside a longer hit (e.g. "CAA" inside "CAA-related inflammation") is dropped
    hits.sort(key=lambda h: (h.start, -(h.end - h.start)))
    dedup = []
    for h in hits:
        if any(k.start <= h.start and h.end <= k.end for k in dedup):
            continue
        dedup.append(h)
    hits = dedup

    # each concept counts once: its strongest mention
    found: dict[str, float] = {}
    for h in hits:
        if h.negated:
            continue
        cur = found.get(h.concept)
        if cur is None or abs(h.contribution) > abs(cur):
            found[h.concept] = h.contribution
    found = {k: v for k, v in found.items() if v != 0}
    score = round(sum(found.values()), 2)

    # the requirement needs confident (not negated, not uncertain) mentions
    present = {h.concept for h in hits
               if not h.negated and not h.other_person and not h.uncertain and h.contribution > 0}
    req = (not profile.required_groups) or any(all(c in present for c in g) for g in profile.required_groups)

    if score >= profile.likely_threshold and req:
        cls = "Likely"
    elif score >= profile.possible_threshold:
        cls = "Possible"
    else:
        cls = "Unlikely"
    return Result(report_id, source, text, score, cls, req, found, hits, dict(meta or {}))


def analyze_many(reports, profile: Profile, progress=None):
    """reports: iterable of (id, source, text[, meta]). progress(i, n) optional."""
    reports = list(reports)
    out = []
    for i, rep in enumerate(reports, 1):
        rid, src, txt = rep[:3]
        out.append(analyze(txt, profile, rid, src, rep[3] if len(rep) > 3 else None))
        if progress:
            progress(i, len(reports))
    return out
