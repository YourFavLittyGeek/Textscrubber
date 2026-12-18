"""Accio matching engine.

Finds concepts (groups of synonymous keywords) in free-text reports, checks the
context of each hit (negated, uncertain, historical, clinical-history section)
and turns the evidence into a weighted score and a three-level classification.
"""
from __future__ import annotations

import json
import re
from bisect import bisect_right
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
SCOPE_BREAK = (r"\b(?:but|however|although|though|except|whereas|yet|aside from|apart from|which|"
               r"(?:and |while )?there (?:is|are|was|were)(?! no\b)(?! not\b))\b|[;:]")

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

# Temporal change cues (annotation only — they do not change the score)
CHANGE_CUES = [
    ("resolved", r"resolv\w*|resolution|no longer (?:seen|visible|present)|disappear\w*"),
    ("new", r"new|newly|interval (?:development|appearance)|developed|emerging|de novo"),
    ("increased", r"increas\w*|enlarg\w*|progress\w*|worse\w*|more (?:numerous|extensive|prominent)|expan\w*"),
    ("decreased", r"decreas\w*|improv\w*|smaller|regress\w*|less (?:extensive|prominent|conspicuous)|reduc\w*"),
    ("stable", r"stable|unchanged|no (?:significant |interval )?change|similar|persistent|persists"),
]
CHANGE_RE = [(k, re.compile(r"(?<![\w])(?:" + v + r")(?![\w])", re.I)) for k, v in CHANGE_CUES]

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
# "?" is a cue ("?CAA-ri", "edema?") but not inside a URL or code ("a?b=1")
UNCERTAIN_RE = re.compile(r"(?:(?<![\w])(?:" + "|".join(UNCERTAIN[:-1]) + r")(?![\w]))|(?<!\w)\?|\?(?!\w)",
                          re.IGNORECASE)
PROBABLE_RE = _cue_regex(PROBABLE)
PSEUDO_RE = _cue_regex(PSEUDO_NEG)
EXPERIENCER_RE = _cue_regex(EXPERIENCER)
PATIENT_SUBJECT_RE = re.compile(r"\b(?:the patient|patient|in the patient|this patient|he|she|they)\b"
                                r"(?!'s)(?! ?(?:'s|s'))", re.IGNORECASE)


def EXPERIENCER_RE_LAST(text):
    """End of the last other-person cue in text (0 if none)."""
    ms = list(EXPERIENCER_RE.finditer(text))
    return ms[-1].end() if ms else 0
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
    combined: re.Pattern | None = field(default=None, repr=False)

    def compile(self):
        self.patterns = [term_to_regex(t) for t in self.terms if t.strip()]
        # all synonyms in one regex (longest first), each keeping its own case rule: one scan per concept
        alts = sorted(self.patterns, key=lambda p: -len(p.pattern))
        self.combined = re.compile("|".join(
            f"(?{'i' if p.flags & re.IGNORECASE else '-i'}:{p.pattern})" for p in alts)) if alts else None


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


def edit_distance(a: str, b: str, limit: int = 2) -> int:
    """Damerau–Levenshtein (optimal string alignment) with early exit above `limit`."""
    if a == b:
        return 0
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev2, prev = None, list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        cur = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cost = a[i - 1] != b[j - 1]
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        if min(cur) > limit:
            return limit + 1
        prev2, prev = prev, cur
    return prev[-1]


WORD_RE = re.compile(r"[A-Za-z][A-Za-z\-]{5,}")


# Numbers pulled out of reports ("Measurements"): e.g. aneurysm size in mm, ejection fraction in %.
UNIT_ALIASES = {"mm": {"mm": 1, "millimetre": 1, "millimeter": 1, "cm": 10, "centimetre": 10, "centimeter": 10},
                "cm": {"cm": 1, "centimetre": 1, "centimeter": 1, "mm": 0.1, "millimetre": 0.1, "millimeter": 0.1},
                "ml": {"ml": 1, "mls": 1, "cc": 1, "millilitre": 1, "milliliter": 1},
                "%": {"%": 1, "percent": 1, "per cent": 1}}
_NUM = r"(\d+(?:[.,]\d+)?)"
NEAR_CHARS = 40
LOC_UNKNOWN = "location not stated"
# a size that names its own part ("a 4 mm neck", "3 mm dome") belongs to that part, not to the main finding
PART_AFTER_RE = re.compile(r"\s*(?:wide\s+|long\s+)?(neck|dome|stalk|base|width|daughter sac|bleb)\b", re.I)

PRIOR_RE = re.compile(r"\b(?:previously|previous|prior|formerly|before|from|compared (?:with|to)|was)\b[\s:,(]*"
                      r"(?:measuring|measured|of|at|approximately|approx\.?|about|~)?\s*$", re.IGNORECASE)
NUMBER_WORDS = {"no": 0, "none": 0, "zero": 0, "a single": 1, "single": 1, "one": 1, "two": 2, "three": 3,
                "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
                "twelve": 12, "a solitary": 1, "solitary": 1}   # vague words ("multiple") give no number
_COUNT_WORD = "|".join(sorted((re.escape(k) for k in NUMBER_WORDS), key=len, reverse=True))


@dataclass
class Measurement:
    name: str
    near: list[str] = field(default_factory=list)   # words that must be in the same sentence
    unit: str = ""                                  # mm, cm, ml, % or any literal unit; "" = number after the word
    pick: str = "max"                               # max / min / first
    pattern: str = ""                               # advanced: own regex, group 1 = the number
    min_change: float = 0                           # follow-up: smaller changes count as stable
    locations: dict = field(default_factory=dict)   # follow each one separately: label -> terms
    midline: list = field(default_factory=list)     # locations without a side (ACOM, basilar tip)
    loc_res: list = field(default_factory=list, repr=False)
    near_re: re.Pattern | None = field(default=None, repr=False)
    value_re: re.Pattern | None = field(default=None, repr=False)
    factors: dict = field(default_factory=dict, repr=False)

    def compile(self):
        def alt(ts):   # keep each term's own case rule: "MCA" capitals only, "basilar tip" any case
            return "|".join(f"(?i:{r.pattern})" if r.flags & re.IGNORECASE else f"(?:{r.pattern})"
                            for r in map(term_to_regex, ts))
        self.loc_res = [(name, re.compile(alt(ts)),
                         name in self.midline) for name, ts in self.locations.items() if ts]
        terms = [t for t in self.near if t.strip()]
        self.near_re = (re.compile("|".join(f"(?:{term_to_regex(t).pattern})" for t in terms), re.IGNORECASE)
                        if terms else None)
        if self.pattern:
            self.value_re = re.compile(self.pattern, re.IGNORECASE)
            return
        u = self.unit.strip().lower()
        if u:
            self.factors = UNIT_ALIASES.get(u, {u: 1})
            units = "|".join(re.escape(k) for k in sorted(self.factors, key=len, reverse=True))
            dims = rf"{_NUM}(?:\s*(?:x|×|\*|by)\s*{_NUM})?(?:\s*(?:x|×|\*|by)\s*{_NUM})?"
            tail = r"(?![a-z])" if u[-1].isalpha() else ""
            self.value_re = re.compile(rf"(?<![\w.]){dims}\s*({units}){tail}", re.IGNORECASE)
        else:
            self.value_re = None   # number right after a "near" word, e.g. "Fazekas grade 2", "BI-RADS 4"

    def to_dict(self):
        d = {"name": self.name, "near": self.near, "unit": self.unit, "pick": self.pick}
        if self.min_change:
            d["min_change"] = self.min_change
        if self.locations:
            d["locations"] = self.locations
            d["midline"] = self.midline
        if self.pattern:
            d["pattern"] = self.pattern
        return d

    def find(self, text: str, sentences):
        vals = [v for v, _loc in self.find_all(text, sentences)]
        return _pick(vals, self.pick)

    def find_by_location(self, text: str, sentences) -> dict:
        """{location label: value}; "" = no location given. Only for measurements with locations."""
        by = {}
        for v, loc in self.find_all(text, sentences):
            by.setdefault(loc, []).append(v)
        return {k: _pick(v, self.pick) for k, v in by.items()}

    def _locate(self, sent, pos):
        """Nearest location in the sentence to position pos, with its side: 'Left MCA', 'ACOM'."""
        # the clause around the value first ("Right MCA aneurysm 8 mm, ACOM aneurysm 3 mm"), then the sentence
        cuts = [0] + [c.end() for c in CLAUSE_RE.finditer(sent)] + [len(sent) + 1]
        lo = max(c for c in cuts if c <= pos)
        hi = min((c for c in cuts if c > pos), default=len(sent))
        best = None
        for name, rx, midline in self.loc_res:
            for m in rx.finditer(sent):
                g = max(0, m.start() - pos, pos - m.end())
                same = lo <= m.start() < hi
                key = (0 if same else 1, g)
                if (same or g <= 80) and (best is None or key < best[0]):
                    best = (key, name, midline, m)
        if best is None:
            return ""
        _g, name, midline, m = best
        if midline:
            return name
        before = SIDE_BEFORE.search(sent[max(0, m.start() - 28):m.start()])
        after = SIDE_AFTER.match(sent[m.end():m.end() + 36])
        side = (before or after)
        if not side:
            return name
        w = (side.group("s") or side.groupdict().get("s2") or "").lower()
        return ("Left " if w in ("left", "lt", "l") else "Right " if w in ("right", "rt", "r") else "Bilateral ") + name

    def find_all(self, text: str, sentences):
        """[(value, location label)] for every value found."""
        return [(v, loc) for v, loc, _s, _how in self.scan(text, sentences)]

    def scan(self, text: str, sentences):
        """[(value, location label, sentence, how the location was found)] — the evidence for each value.
        how: "same sentence", "previous sentence" (carried over), or "" (no location)."""
        out = []
        prev_had_near, carried_loc = False, ""
        for a, b in sentences:
            sent = text[a:b]
            nears = list(self.near_re.finditer(sent)) if self.near_re else [None]
            if self.near_re:
                # a negated mention ("not an aneurysm") gives no measurement
                nears = [nm for nm in nears if not _context(sent, nm.start(), nm.end())[0]]
                if not nears and prev_had_near and PRONOUN_START.match(sent):
                    nears = [_Here()]        # "There is an aneurysm at the left MCA. It measures 6 mm."
            here_loc = ""
            if self.loc_res:
                found_locs = [self._locate(sent, m.start()) for _n, rx, _mid in self.loc_res for m in rx.finditer(sent)]
                here_loc = found_locs[-1] if found_locs else ""
            if self.near_re and not nears:
                prev_had_near = False
                carried_loc = here_loc or carried_loc
                continue
            hits = []                        # (value, position in sentence)
            if self.value_re is not None:
                # a value given as the earlier one ("previously 25 mm", "from 25 mm to 20 mm") is history
                found = [m for m in self.value_re.finditer(sent)
                         if not PRIOR_RE.search(sent[max(0, m.start() - 22):m.start()])]
                if self.near_re:
                    def own_part(m):
                        pm = PART_AFTER_RE.match(sent, m.end())
                        return pm and not self.near_re.search(pm.group(1))
                    found = [m for m in found if not own_part(m)]
                if self.near_re:
                    # each word takes its nearest number, within 40 characters ("1.2 cm aneurysm with a 4 mm neck")
                    def gap(m, nm):
                        return max(0, nm.start() - m.end(), m.start() - nm.end())
                    window = NEAR_CHARS if not isinstance(nears[0], _Here) else len(sent)
                    chosen = {id(m): m for m in (min(found, key=lambda m, nm=nm: gap(m, nm), default=None)
                                                 for nm in nears)
                              if m is not None and any(gap(m, nm) <= window for nm in nears)}
                    # list style: "Aneurysms: right MCA 6 mm; ACOM 3 mm" - a size right after an artery counts
                    if self.loc_res and not isinstance(nears[0], _Here):
                        for _n, rx, _mid in self.loc_res:
                            for lm in rx.finditer(sent):
                                nxt = [m for m in found if 0 <= m.start() - lm.end() <= 24
                                       and LOC_GAP_RE.fullmatch(sent[lm.end():m.start()])]
                                if nxt:
                                    chosen.setdefault(id(nxt[0]), nxt[0])
                    found = sorted(chosen.values(), key=lambda m: m.start())
                for m in found:
                    if self.pattern:
                        nums = [m.group(1)]
                        f = 1
                    else:
                        nums = [g for g in m.groups()[:3] if g]
                        f = self.factors.get(m.group(4).lower(), 1)
                    hits += [(float(x.replace(",", ".")) * f, m.start()) for x in nums]
            else:
                # no unit: a number right after the word ("Fazekas grade 2", "BI-RADS 4") or a count right
                # before it ("5 microbleeds", "two aneurysms"); "no microbleeds" is negated, so not counted
                for nm in nears:
                    if isinstance(nm, _Here):
                        continue
                    m = re.match(r"[\s:=\-]*(?:grade|score|category|class|of|is|was|count|number|n)?[\s:=\-]*"
                                 + _NUM + r"(?![\d.]*\s*(?:mm|cm|ml|%|x\b))",
                                 sent[nm.end():nm.end() + 30], re.IGNORECASE)
                    if m:
                        hits.append((float(m.group(1).replace(",", ".")), nm.start()))
                        continue
                    bm = COUNT_BEFORE.search(sent[max(0, nm.start() - 40):nm.start()])
                    if bm:
                        w = bm.group(1).lower()
                        hits.append((float(w) if w.isdigit() else float(NUMBER_WORDS[w]), nm.start()))
            for v, pos in hits:
                here = self._locate(sent, pos) if self.loc_res else ""
                loc = (here or carried_loc) if self.loc_res else ""
                how = "same sentence" if here else "previous sentence" if loc else ""
                out.append((v, loc, sent.strip(), how))
            prev_had_near = True
            carried_loc = here_loc or carried_loc
        return out


class _Here:
    """Stands for a measured thing named in the previous sentence ("It measures 6 mm")."""
    def start(self):
        return 0

    def end(self):
        return 0


def _pick(vals, pick):
    if not vals:
        return None
    v = {"min": min(vals), "first": vals[0]}.get(pick, max(vals))
    return int(v) if float(v).is_integer() else round(v, 2)


LOC_GAP_RE = re.compile(r"[\s:=\-–]*(?:(?:bifurcation|segment|origin|terminus|tip|apex|junction|aneurysm|"
                        r"aneurysms|sac|measuring|measures)[\s:=\-–]*)*", re.IGNORECASE)
CLAUSE_RE = re.compile(r"[,;]|\b(?:and|with|whereas|while|plus)\b", re.IGNORECASE)
PRONOUN_START = re.compile(r"\s*(?:it|this|which|this lesion|the lesion|the sac|this measures|it measures)\b",
                           re.IGNORECASE)
SIDE_BEFORE = re.compile(r"(?:(?<![\w])(?P<s>left|right|bilateral|lt|rt)(?:[\s\-]+sided)?|(?<![\w])(?-i:(?P<s2>L|R)))"
                         r"[\s\-]+(?:[a-z]+[\s\-]+){0,2}$", re.IGNORECASE)
SIDE_AFTER = re.compile(r"(?:[\s\-]+(?:bifurcation|origin|segment|terminus|aneurysm|junction|tip)){0,2}"
                        r"[\s,(]*(?:on the\s+|of the\s+)?(?P<s>left|right|bilateral)\b", re.IGNORECASE)
COUNT_BEFORE = re.compile(r"(?:^|[^\w.])(" + r"\d+|" + _COUNT_WORD + r")(?!\s*(?:mm|cm|ml|cc|%|x\b|×|\.\d))\s+"
                          r"(?:(?!(?:with|of|and|or|in|at|on|since|from|for|to|years?|yrs?|aged|old|months?|days?|"
                          r"weeks?|patient|than|by)\b)[a-z\-]+\s+){0,3}$", re.IGNORECASE)


@dataclass
class Profile:
    name: str
    description: str = ""
    likely_threshold: float = 5
    possible_threshold: float = 2
    impression_bonus: float = 1.5
    fuzzy: bool = True
    sections: bool = True      # False for non-report text (surveys, notes): no history/impression weighting
    concepts: list[Concept] = field(default_factory=list)
    # list of groups; requirement is met when ALL concepts of ANY group are present
    required_groups: list[list[str]] = field(default_factory=list)
    measurements: list[Measurement] = field(default_factory=list)
    any_re: re.Pattern | None = field(default=None, repr=False, compare=False)
    fuzzy_vocab: list = field(default_factory=list, repr=False, compare=False)
    fuzzy_cache: dict = field(default_factory=dict, repr=False, compare=False)
    provenance: dict = field(default_factory=dict, repr=False, compare=False)   # 1.8.8 F9 (learned profiles)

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
            fuzzy=bool(d.get("fuzzy", True)),
            sections=bool(d.get("sections", True)),
            concepts=[Concept(c["name"], float(c.get("weight", 1)), list(c.get("terms", [])))
                      for c in d.get("concepts", [])],
            required_groups=[list(g) for g in d.get("required_groups", [])],
            measurements=[Measurement(m["name"], list(m.get("near", [])), str(m.get("unit", "")),
                                      str(m.get("pick", "max")), str(m.get("pattern", "")),
                                      float(m.get("min_change", 0) or 0),
                                      {k: list(v) for k, v in m.get("locations", {}).items()},
                                      list(m.get("midline", [])))
                          for m in d.get("measurements", [])],
            provenance=dict(d.get("provenance") or {}),
        )
        for c in p.concepts:
            c.compile()
        for m in p.measurements:
            m.compile()
        pats = [pt for c in p.concepts for pt in c.patterns]
        # one combined case-insensitive search used only as a quick "anything here?" pre-filter
        p.any_re = re.compile("|".join(f"(?:{pt.pattern})" for pt in pats), re.IGNORECASE) if pats else None
        # typo-tolerance vocabulary: single, non-acronym words of 7+ letters
        p.fuzzy_vocab = []
        for c in p.concepts:
            for t in c.terms:
                t = t.strip()
                if " " in t or len(t.rstrip("*")) < 7 or sum(ch.isupper() for ch in t) >= 2:
                    continue
                p.fuzzy_vocab.append((c.name, t.rstrip("*").lower(), t.endswith("*")))
        p.fuzzy_cache = {}
        return p

    def fuzzy_lookup(self, word: str):
        """Return concept name if `word` is a 1–2 letter misspelling of a profile term."""
        w = word.lower()
        if w in self.fuzzy_cache:
            return self.fuzzy_cache[w]
        # every candidate within the typo limit; accepted only if the closest ones all belong to ONE concept.
        # A word equally close to two concepts' terms is ambiguous and is not matched (it was the first
        # candidate in profile order before, which made the result depend on concept order).
        cands = []
        for concept, stem, prefix in self.fuzzy_vocab:
            cand = w[:len(stem) + 1] if prefix else w
            if abs(len(cand) - len(stem)) > 2:
                continue
            limit = 2 if len(stem) >= 11 else 1
            d = edit_distance(cand, stem, limit)
            if prefix and d > limit:
                d = edit_distance(w[:len(stem)], stem, limit)
            if d == 0:
                cands = []          # an exact term match is handled by the regex search, never as a typo
                break
            if d <= limit:
                cands.append((d, concept))
        found = None
        if cands:
            best = min(d for d, _c in cands)
            concepts = {c for d, c in cands if d == best}
            found = concepts.pop() if len(concepts) == 1 else None
        self.fuzzy_cache[w] = found
        return found

    def to_dict(self) -> dict:
        return {
            "name": self.name, "description": self.description,
            "likely_threshold": self.likely_threshold, "possible_threshold": self.possible_threshold,
            "impression_bonus": self.impression_bonus, "fuzzy": self.fuzzy,
            **({} if self.sections else {"sections": False}),
            "concepts": [{"name": c.name, "weight": c.weight, "terms": c.terms} for c in self.concepts],
            "required_groups": self.required_groups,
            **({"measurements": [m.to_dict() for m in self.measurements]} if self.measurements else {}),
            **({"provenance": self.provenance} if self.provenance else {}),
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
    fuzzy: bool = False          # matched despite a spelling mistake
    change: str = ""             # new / increased / decreased / stable / resolved
    nested_in: str = ""          # inside a longer matched term: shown as evidence, scores 0

    @property
    def status(self) -> str:
        if self.nested_in:
            return f"part of “{self.nested_in}” (0 points)"
        if self.negated:
            return "negated"
        if self.other_person:
            return "family / other person"
        flags = [n for n, v in (("uncertain", self.uncertain), ("probable", self.probable),
                                ("historical", self.historical), ("typo-matched", self.fuzzy)) if v]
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
    measures: dict = field(default_factory=dict)   # measurement name -> number
    measure_evidence: list = field(default_factory=list)  # one dict per value found (see Measurement.scan)
    others: dict = field(default_factory=dict)     # other profiles run at the same time: name -> summary


# --------------------------------------------------------------------------- #
# Matching view: the report is never altered. Matching runs on a "view" in which
# look-alike characters are made plain (same length) and invisible characters are
# removed; every match position is mapped back to the original text.
# --------------------------------------------------------------------------- #
_SAME_LEN = str.maketrans({
    "\r": "\n", "\u00a0": " ", "\u2007": " ", "\u202f": " ", "\u2009": " ", "\u200a": " ", "\u3000": " ",
    "\u2002": " ", "\u2003": " ", "\u2028": "\n", "\u2029": "\n", "\u0085": "\n", "\t": " ",
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2212": "-", "\ufe63": "-", "\uff0d": "-",
    "\u2018": "'", "\u2019": "'", "\u02bc": "'", "\uff1a": ":", "\uff1f": "?", "\uff0c": ",",
})
_INVISIBLE_RE = re.compile("[\u00ad\u200b\u200c\u200d\u2060\ufeff\u180e\u200e\u200f\u202a-\u202e\u2066-\u2069]")


def matching_view(text: str):
    """Return (view, index) where view[i] corresponds to text[index[i]]; index is None if no
    character was removed (the common, fast case)."""
    view = text.translate(_SAME_LEN)
    if not _INVISIBLE_RE.search(view):
        return view, None
    index, keep = [], []
    for i, ch in enumerate(view):
        if not _INVISIBLE_RE.match(ch):
            keep.append(ch)
            index.append(i)
    index.append(len(text))
    return "".join(keep), index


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


SENT_RE = re.compile(r"(?:[^.\n!?]|\.(?=\d)|(?<!\w)\?|\?(?!\s|$))+(?:[.!](?!\d)|(?<=\w)\?|\n|$)")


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
    # another person's finding only within the same clause, and not once the patient is named again
    # ("Father had CAA; patient has cSS": the cSS belongs to the patient)
    other = bool(EXPERIENCER_RE.search(before)) and not PATIENT_SUBJECT_RE.search(
        before[EXPERIENCER_RE_LAST(before):])
    # "cannot exclude X" is uncertainty, not negation - only for the mention it refers to
    if negated and re.search(r"can ?not (?:be )?(?:exclude|rule)|cannot exclude|not excluded",
                             win + " " + after_scope[:40], re.I):
        negated, uncertain = False, True
    return negated, uncertain, probable, historical, other


def _change(sentence: str, start: int, end: int) -> str:
    """Temporal change of a finding from cues near it in the same sentence."""
    window = sentence[max(0, start - 60): end + 60]
    for kind, rx in CHANGE_RE:
        if rx.search(window):
            return kind
    return ""


def analyze(text: str, profile: Profile, report_id: str = "", source: str = "", meta: dict | None = None) -> Result:
    original = text or ""
    text, index = matching_view(original)
    sections = _sections(text)
    sec_starts = [s for s, _e, _k in sections]

    def section_of(pos):
        if not profile.sections:
            return "findings"
        return sections[max(0, bisect_right(sec_starts, pos) - 1)][2] if sections else "findings"

    def orig(pos):
        return index[pos] if index is not None else pos

    hits: list[Hit] = []
    # scan the whole report once per concept, then hand each match to its sentence
    raw = [(c, m.start(), m.end()) for c in profile.concepts if c.combined is not None
           for m in c.combined.finditer(text)]
    fuzzy_on = profile.fuzzy and profile.fuzzy_vocab
    measures, evidence = {}, []
    if profile.measurements:
        sl = list(_sentences(text))
        for mdef in profile.measurements:
            for v, loc, sent, how in mdef.scan(text, sl):
                evidence.append({"Measurement": mdef.name, "Value": v, "Unit": mdef.unit or "",
                                 "Location": (loc or LOC_UNKNOWN) if mdef.loc_res else "",
                                 "Location from": how, "Sentence": sent})
            v = mdef.find(text, sl)
            if v is not None:
                measures[mdef.name] = v
            if mdef.loc_res:
                for loc, lv in mdef.find_by_location(text, sl).items():
                    measures[f"{mdef.name} @ {loc or LOC_UNKNOWN}"] = lv
    if not raw and not (fuzzy_on and any(profile.fuzzy_lookup(w.group()) for w in WORD_RE.finditer(text))):
        return Result(report_id, source, original, 0, "Unlikely", not profile.required_groups, {}, [],
                      dict(meta or {}), measures, evidence)
    sents = list(_sentences(text))
    s_starts = [a for a, _b in sents]
    by_sent: dict[int, list] = {}
    for c, a, e in raw:
        k = bisect_right(s_starts, a) - 1
        if k >= 0 and e <= sents[k][1]:                 # never across a sentence boundary
            by_sent.setdefault(k, []).append((c, a - sents[k][0], e - sents[k][0], False))
    if fuzzy_on:
        concept_by_name = {c.name: c for c in profile.concepts}
        for w in WORD_RE.finditer(text):
            k = bisect_right(s_starts, w.start()) - 1
            if k < 0 or w.end() > sents[k][1]:
                continue
            rel = w.start() - sents[k][0]
            if any(a <= rel < e for _c, a, e, _f in by_sent.get(k, ())):
                continue
            cname = profile.fuzzy_lookup(w.group())
            if cname:
                by_sent.setdefault(k, []).append((concept_by_name[cname], rel, rel + len(w.group()), True))
    for k in sorted(by_sent):
        s_start, s_end = sents[k]
        sentence = text[s_start:s_end]
        spans = [(c, a, e, sentence[a:e], f) for c, a, e, f in by_sent[k]]
        for concept, ms, me, mtext, is_fuzzy in spans:
            neg, unc, prob, hist, other = _context(sentence, ms, me)
            sec = section_of(s_start + ms)
            o_s, o_e = orig(s_start + ms), orig(s_start + me - 1) + 1
            h = Hit(concept.name, original[o_s:o_e], o_s, o_e,
                    original[orig(s_start):orig(s_end - 1) + 1].strip() if index else sentence.strip(), sec,
                    neg, unc, hist,
                    probable=prob, other_person=other, fuzzy=is_fuzzy, change=_change(sentence, ms, me))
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
    # sorted by start, longest first: a hit is nested iff it ends within the furthest end seen so far
    # (O(n log n); the earlier pairwise check took 9 s on a 1 MB report)
    # The nested hit is kept as evidence (0 points) so a reviewer can see it was recognised; scoring is unchanged
    # (counting both would score "CAA-related inflammation" as CAA-ri plus CAA).
    dedup, reach, outer = [], -1, None
    for h in hits:
        if h.end <= reach:
            if h.concept != outer.concept:
                h.nested_in, h.contribution = outer.term, 0.0
                dedup.append(h)
            continue
        dedup.append(h)
        outer = h
        reach = max(reach, h.end)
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
    return Result(report_id, source, original, score, cls, req, found, hits, dict(meta or {}), measures, evidence)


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
