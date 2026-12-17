"""Suggest profile terms from example reports (no AI: plain counting).

Words and 2-3 word phrases are counted in reports labelled positive and negative. A phrase is suggested
when it is much more common in positive reports (smoothed log-odds ratio), seen in enough of them, and not
already covered by the profile. Phrases more common in negative reports are offered as "points against".
"""
from __future__ import annotations

import math
import re
from collections import Counter

STOP = set("""a an the and or of in on at to for with without by from as is are was were be been being this that these
those there here it its which who whom whose than then into onto over under above below between within no not
nor but if so such may might can could should would will shall has have had do does did done also again further
seen noted identified demonstrated shows show showing seen there's patient report reported study exam
examination image images imaging series sequence sequences mm cm left right bilateral both side sided""".split())
WORD = re.compile(r"[a-z][a-z\-']+")


def _grams(text, n_max=3):
    out = set()
    for chunk in re.split(r"[,.;:()\n]+", (text or "").lower()):     # phrases never cross punctuation
        words = [w for w in WORD.findall(chunk) if len(w) > 1]
        for n in range(1, n_max + 1):
            for i in range(len(words) - n + 1):
                g = words[i:i + n]
                if any(w in STOP for w in g) or (n == 1 and len(g[0]) < 4):
                    continue
                out.add(" ".join(g))
    return out


def suggest_terms(positive, negative, existing=(), top=40, min_docs=3):
    """positive / negative: lists of report texts. Returns (for_list, against_list); each item is
    dict(term, pos, neg, pos_pct, neg_pct, score)."""
    pos_c, neg_c = Counter(), Counter()
    for t in positive:
        pos_c.update(_grams(t))
    for t in negative:
        neg_c.update(_grams(t))
    n_pos, n_neg = max(len(positive), 1), max(len(negative), 1)
    have = [re.compile(r"\b" + re.escape(e.lower().rstrip("*")), re.I) for e in existing if e.strip()]

    def covered(term):
        return any(h.search(term) for h in have)

    def rows(a, b, na, nb):
        res = []
        for term, k in a.items():
            if k < min_docs or covered(term):
                continue
            j = b.get(term, 0)
            score = math.log(((k + 0.5) / (na - k + 0.5)) / ((j + 0.5) / (nb - j + 0.5)))
            if score <= 1.0:
                continue
            res.append({"term": term, "pos": k if a is pos_c else j, "neg": j if a is pos_c else k,
                        "score": round(score, 2)})
        # prefer the longer phrase when a shorter one is almost always part of it
        res.sort(key=lambda d: (-d["score"], -len(d["term"])))
        kept = []
        for d in res:
            if any(d["term"] in k["term"] and abs(k["pos"] - d["pos"]) <= 1 for k in kept):
                continue
            kept.append(d)
            if len(kept) >= top:
                break
        for d in kept:
            d["pos_pct"] = round(100 * d["pos"] / n_pos)
            d["neg_pct"] = round(100 * d["neg"] / n_neg)
        return kept
    return rows(pos_c, neg_c, n_pos, n_neg), rows(neg_c, pos_c, n_neg, n_pos)[:max(10, top // 4)]
