"""Research utilities: patient roll-up, validation statistics, review samples, provenance."""
from __future__ import annotations

import hashlib
import json
import math
import random
from collections import defaultdict
from pathlib import Path

RANK = {"Likely": 2, "Possible": 1, "Unlikely": 0}
POSITIVE_WORDS = {"1", "yes", "y", "true", "t", "positive", "pos", "+", "present", "likely", "caa-ri",
                  "case", "confirmed"}
NEGATIVE_WORDS = {"0", "no", "n", "false", "f", "negative", "neg", "-", "absent", "unlikely", "control",
                  "none"}


# --------------------------------------------------------------------------- #
# Provenance
# --------------------------------------------------------------------------- #
def sha256_file(path, limit_mb=2048) -> str:
    h = hashlib.sha256()
    p = Path(path)
    if p.is_dir():
        for f in sorted(p.rglob("*")):
            if f.is_file():
                h.update(str(f.relative_to(p)).encode())
                h.update(f.read_bytes())
    else:
        with open(p, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
    return h.hexdigest()


def sha256_profile(profile) -> str:
    return hashlib.sha256(json.dumps(profile.to_dict(), sort_keys=True).encode()).hexdigest()


# --------------------------------------------------------------------------- #
# Patient-level roll-up
# --------------------------------------------------------------------------- #
def date_key(v: str) -> str:
    """Sortable ISO form of a report date. Text dates such as 04/03/2026 used to sort as text, so
    "First Likely date" could pick the wrong report. Day/month order: dd/mm unless that is impossible."""
    import re
    s = str(v or "").strip()
    m = re.match(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    if m:
        return f"{m[1]}-{int(m[2]):02d}-{int(m[3]):02d}{s[m.end():]}"
    m = re.match(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", s)
    if m:
        a, b = int(m[1]), int(m[2])
        d, mo = (b, a) if b > 12 else (a, b)
        return f"{m[3]}-{mo:02d}-{d:02d}{s[m.end():]}"
    return s


def patient_rollup(results):
    """One row per patient (MRN): highest class across all their reports."""
    by, shown = defaultdict(list), {}
    for r in results:
        if r.meta.get("Duplicate"):          # marked duplicate reports are not counted twice
            continue
        raw = r.meta.get("MRN") or r.report_id
        k = norm_id(raw)                       # "001234", "1234" and " 1234 " are one patient
        shown.setdefault(k, raw)
        by[k].append(r)
    rows = []
    for k, rs in by.items():
        mrn = shown[k]
        best = max(rs, key=lambda r: (RANK[r.classification], r.score))
        dated = sorted(rs, key=lambda r: date_key(r.meta.get("Report date", "")))
        first_pos = next((r for r in dated if r.classification == "Likely"), None)
        first_any = next((r for r in dated if r.classification != "Unlikely"), None)
        rows.append({
            "MRN": mrn, "Reports": len(rs),
            "Likely reports": sum(r.classification == "Likely" for r in rs),
            "Possible reports": sum(r.classification == "Possible" for r in rs),
            "Patient classification": best.classification, "Max score": best.score,
            "First Likely date": first_pos.meta.get("Report date", "") if first_pos else "",
            "First Likely accession": first_pos.meta.get("Accession", "") if first_pos else "",
            "First Likely/Possible date": first_any.meta.get("Report date", "") if first_any else "",
        })
    rows.sort(key=lambda d: (-RANK[d["Patient classification"]], -d["Max score"]))
    return rows


# --------------------------------------------------------------------------- #
# Validation statistics
# --------------------------------------------------------------------------- #
def wilson(k, n, z=1.96):
    """Proportion with Wilson 95 % confidence interval."""
    if n == 0:
        return (float("nan"),) * 3
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    m = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return p, max(0.0, c - m), min(1.0, c + m)


def parse_label(v):
    s = str(v).strip().lower()
    if s in POSITIVE_WORDS:
        return True
    if s in NEGATIVE_WORDS:
        return False
    return None


def metrics(pairs):
    """pairs: list of (predicted_bool, truth_bool)."""
    tp = sum(p and t for p, t in pairs)
    fp = sum(p and not t for p, t in pairs)
    fn = sum((not p) and t for p, t in pairs)
    tn = sum((not p) and (not t) for p, t in pairs)
    n = tp + fp + fn + tn
    out = {"TP": tp, "FP": fp, "FN": fn, "TN": tn, "N": n,
           "Sensitivity": wilson(tp, tp + fn), "Specificity": wilson(tn, tn + fp),
           "PPV": wilson(tp, tp + fp), "NPV": wilson(tn, tn + fn), "Accuracy": wilson(tp + tn, n)}
    prec, rec = out["PPV"][0], out["Sensitivity"][0]
    out["F1"] = (2 * prec * rec / (prec + rec)) if prec + rec and not math.isnan(prec + rec) else float("nan")
    # Cohen's kappa
    if n:
        po = (tp + tn) / n
        pe = ((tp + fp) * (tp + fn) + (fn + tn) * (fp + tn)) / (n * n)
        out["Kappa"] = (po - pe) / (1 - pe) if pe != 1 else float("nan")
    else:
        out["Kappa"] = float("nan")
    return out


def norm_id(v) -> str:
    """Identifiers compared as text, ignoring spaces and the leading zeros Excel drops from numbers
    (label file "1234" must match report MRN "001234")."""
    s = str(v or "").strip()
    return s.lstrip("0") or s if s.isdigit() else s.upper()


def match_labels(results, labels, key):
    """labels: {key_value: bool}. key: 'MRN' or 'Accession'. Returns list of (result, truth).

    With key 'MRN' a label describes the PATIENT, so each patient is counted once, using their
    highest-ranked report. (Earlier versions gave every report of the patient the patient's label: a
    CAA-ri patient with four earlier normal scans counted as four false negatives.)"""
    lab = {norm_id(k): v for k, v in labels.items()}
    if key == "MRN":
        best = {}
        for r in results:
            k = norm_id(r.meta.get("MRN") or r.report_id)
            if k in lab and (k not in best or (RANK[r.classification], r.score) >
                             (RANK[best[k].classification], best[k].score)):
                best[k] = r
        return [(r, lab[k]) for k, r in best.items()]
    out = []
    for r in results:
        k = norm_id(r.meta.get(key))
        if k and k in lab:
            out.append((r, lab[k]))
    return out


def validate(results, labels, key):
    """Validation at two operating points plus a score-cut-off table and error list."""
    matched = match_labels(results, labels, key)
    strict = metrics([(r.classification == "Likely", t) for r, t in matched])
    lenient = metrics([(r.classification != "Unlikely", t) for r, t in matched])
    cuts = sorted({0.0} | {float(r.score) for r, _ in matched})
    curve = []
    for c in cuts:
        m = metrics([(r.score >= c and r.score > 0, t) for r, t in matched])
        curve.append({"Score ≥": c, "Sensitivity": m["Sensitivity"][0], "Specificity": m["Specificity"][0],
                      "PPV": m["PPV"][0], "TP": m["TP"], "FP": m["FP"], "FN": m["FN"], "TN": m["TN"]})
    # disagreement at either operating point (Likely-only or Likely+Possible)
    errors = [(r, t) for r, t in matched
              if (r.classification == "Likely") != t or (r.classification != "Unlikely") != t]
    out = {"matched": len(matched), "labels": len(labels), "strict": strict, "lenient": lenient,
           "curve": curve, "errors": errors, "key": key}
    out.update(sampling_weighted(results, matched, key))
    return out


# --------------------------------------------------------------------------- #
# Correction for the stratified review sample
# --------------------------------------------------------------------------- #
def cohort_counts(results, key):
    """Size of each Accio class in the whole run, in the same unit as the labels
    (patients when matching by MRN — their highest-ranked report — otherwise reports)."""
    if key == "MRN":
        best = {}
        for r in results:
            k = norm_id(r.meta.get("MRN") or r.report_id)
            if k not in best or RANK[r.classification] > RANK[best[k]]:
                best[k] = r.classification
        classes = best.values()
    else:
        classes = (r.classification for r in results)
    n = {c: 0 for c in RANK}
    for c in classes:
        n[c] += 1
    return n


def _weighted_table(rows, positive):
    """rows: (class, truth, weight). Weighted TP/FP/FN/TN and the derived proportions."""
    tp = fp = fn = tn = 0.0
    for cls, t, w in rows:
        p = positive(cls)
        if p and t:
            tp += w
        elif p:
            fp += w
        elif t:
            fn += w
        else:
            tn += w
    n = tp + fp + fn + tn
    div = lambda a, b: a / b if b else float("nan")
    out = {"TP": tp, "FP": fp, "FN": fn, "TN": tn, "N": n, "Sensitivity": div(tp, tp + fn),
           "Specificity": div(tn, tn + fp), "PPV": div(tp, tp + fp), "NPV": div(tn, tn + fn),
           "Accuracy": div(tp + tn, n)}
    pr, se = out["PPV"], out["Sensitivity"]
    out["F1"] = 2 * pr * se / (pr + se) if pr == pr and se == se and pr + se else float("nan")
    if n:
        po = (tp + tn) / n
        pe = ((tp + fp) * (tp + fn) + (fn + tn) * (fp + tn)) / (n * n)
        out["Kappa"] = (po - pe) / (1 - pe) if pe != 1 else float("nan")
    else:
        out["Kappa"] = float("nan")
    return out


def sampling_weighted(results, matched, key, reps=1000, seed=2026):
    """Inverse-probability weighting for a sample stratified by Accio's class.

    Each labelled case stands for N_class / n_class cases of the whole cohort (e.g. one sampled Unlikely
    report for 95 real ones). Without this, a stratified sample over-represents Likely/Possible cases and
    makes sensitivity, PPV and NPV look different from the cohort. 95 % CIs: stratified bootstrap
    (resampling within each class, fixed seed). Returns {} when a class present in the cohort has no
    labelled case — the cohort value cannot be estimated then."""
    N = cohort_counts(results, key)
    by = {c: [t for r, t in matched if r.classification == c] for c in RANK}
    missing = [c for c in RANK if N[c] and not by[c]]
    info = {"cohort": N, "sampled": {c: len(by[c]) for c in RANK}}
    if missing or not matched:
        info["weighted_note"] = ("Correction for sampling not possible: no labelled "
                                 + " / ".join(missing) + " cases.") if missing else ""
        return info
    w = {c: (N[c] / len(by[c]) if by[c] else 0.0) for c in RANK}
    info["weights"] = w
    ops = {"strict": lambda c: c == "Likely", "lenient": lambda c: c != "Unlikely"}
    rng = random.Random(seed)
    boots = {o: [] for o in ops}
    for _ in range(reps):
        rows = []
        for c in RANK:
            if by[c]:
                rows += [(c, rng.choice(by[c]), w[c]) for _ in by[c]]
        for o, f in ops.items():
            boots[o].append(_weighted_table(rows, f))
    for o, f in ops.items():
        est = _weighted_table([(c, t, w[c]) for c in RANK for t in by[c]], f)
        for k in ("Sensitivity", "Specificity", "PPV", "NPV", "Accuracy"):
            vals = sorted(b[k] for b in boots[o] if b[k] == b[k])
            lo = vals[int(0.025 * (len(vals) - 1))] if vals else float("nan")
            hi = vals[int(0.975 * (len(vals) - 1))] if vals else float("nan")
            est[k] = (est[k], lo, hi)
        info[o + "_w"] = est
    return info


# --------------------------------------------------------------------------- #
# Review sample
# --------------------------------------------------------------------------- #
def review_sample(results, per_class=None, seed=2026):
    """Stratified random sample for manual review (default 50 Likely, 50 Possible, 100 Unlikely)."""
    per_class = per_class or {"Likely": 50, "Possible": 50, "Unlikely": 100}
    rng = random.Random(seed)
    out = []
    for cls, n in per_class.items():
        pool = [r for r in results if r.classification == cls]
        out += rng.sample(pool, min(n, len(pool)))
    rng.shuffle(out)          # blind the reviewer to Accio's class order
    return out


# --------------------------------------------------------------------------- #
# Inter-rater agreement
# --------------------------------------------------------------------------- #
def kappa(a, b):
    """Cohen's kappa between two lists of booleans."""
    n = len(a)
    if not n:
        return float("nan")
    po = sum(x == y for x, y in zip(a, b)) / n
    pa, pb = sum(a) / n, sum(b) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return (po - pe) / (1 - pe) if pe != 1 else float("nan")


def inter_rater(results, labels1, labels2, key):
    """Reviewer 1 vs reviewer 2, and Accio vs each, on the reports both reviewers labelled."""
    labels1 = {norm_id(k): v for k, v in labels1.items()}
    labels2 = {norm_id(k): v for k, v in labels2.items()}
    common = [k for k in labels1 if k in labels2]
    # same rule as validate(): one row per patient (best report) or per accession
    by_key = {norm_id(r.meta.get(key) if key != "MRN" else (r.meta.get("MRN") or r.report_id)): r
              for r, _t in match_labels(results, {k: True for k in common}, key)}
    common_r = [k for k in common if k in by_key]
    r1 = [labels1[k] for k in common_r]
    r2 = [labels2[k] for k in common_r]
    acc_strict = [by_key[k].classification == "Likely" for k in common_r]
    acc_len = [by_key[k].classification != "Unlikely" for k in common_r]
    return {
        "n": len(common_r),
        "Reviewer 1 vs Reviewer 2": kappa(r1, r2),
        "Accio (Likely) vs Reviewer 1": kappa(acc_strict, r1),
        "Accio (Likely) vs Reviewer 2": kappa(acc_strict, r2),
        "Accio (Likely+Possible) vs Reviewer 1": kappa(acc_len, r1),
        "Accio (Likely+Possible) vs Reviewer 2": kappa(acc_len, r2),
        "Raw agreement R1–R2": (sum(x == y for x, y in zip(r1, r2)) / len(r1)) if r1 else float("nan"),
        "disagreements": [k for k in common_r if labels1[k] != labels2[k]],
    }


# --------------------------------------------------------------------------- #
# Learned weights (L2-regularised logistic regression, pure Python)
# --------------------------------------------------------------------------- #
def _features(result, concept_names):
    """Best certainty-weighted strength of each concept in a report, in [0, 1.5]."""
    best = {}
    for h in result.hits:
        if h.negated or h.other_person:
            continue
        f = 0.5 if h.uncertain else 0.75 if h.probable else 1.0
        f *= 0.5 if h.section == "history" else 1.0
        best[h.concept] = max(best.get(h.concept, 0), f)
    return [best.get(c, 0.0) for c in concept_names]


def fit_logistic(X, y, l2=1.0, iters=3000, lr=0.3):
    n, d = len(X), len(X[0]) if X else 0
    w, b = [0.0] * d, 0.0
    for _ in range(iters):
        gw, gb = [0.0] * d, 0.0
        for xi, yi in zip(X, y):
            z = b + sum(wj * xj for wj, xj in zip(w, xi))
            p = 1 / (1 + math.exp(-max(-30, min(30, z))))
            e = p - yi
            gb += e
            for j in range(d):
                gw[j] += e * xi[j]
        b -= lr * gb / n
        for j in range(d):
            w[j] -= lr * (gw[j] / n + l2 * w[j] / n)
    return w, b


def learn_weights(results, labels, key, profile):
    """Fit concept weights on labelled reports; return a suggested profile dict and a summary."""
    matched = match_labels(results, labels, key)
    names = [c.name for c in profile.concepts]
    X = [_features(r, names) for r, _ in matched]
    y = [1 if t else 0 for _, t in matched]
    if len(set(y)) < 2 or len(y) < 10:
        raise ValueError("Need at least 10 labelled reports including both positives and negatives.")
    w, b = fit_logistic(X, y)
    # scale log-odds to Accio points so the largest |weight| equals the profile's largest |weight|
    old_max = max((abs(c.weight) for c in profile.concepts), default=1) or 1
    new_max = max((abs(x) for x in w), default=1) or 1
    scale = old_max / new_max
    pts = [round(x * scale, 1) for x in w]
    # choose thresholds on the new score: Youden-optimal (Likely) and 90 %-sensitivity (Possible)
    scores = [sum(p * x for p, x in zip(pts, xi)) for xi in X]
    cuts = sorted(set(scores))
    best, sens90 = None, None
    for c in cuts:
        m = metrics([(s >= c and s > 0, bool(t)) for s, t in zip(scores, y)])
        se, sp = m["Sensitivity"][0], m["Specificity"][0]
        if se == se and sp == sp:
            j = se + sp - 1
            if best is None or j > best[0]:
                best = (j, c, se, sp)
            if se >= 0.9:
                sens90 = c
    likely = best[1] if best else profile.likely_threshold
    possible = min(sens90 if sens90 is not None else likely, likely)
    d = profile.to_dict()
    d["name"] = f"{profile.name} (learned)"
    d["description"] = (f"Weights learned by logistic regression from {len(y)} labelled reports "
                        f"({sum(y)} positive). Original profile: {profile.name}. " + profile.description)
    for c, p in zip(d["concepts"], pts):
        c["weight"] = p
    d["impression_bonus"] = 1.0      # thresholds were fitted on unboosted scores
    d["likely_threshold"] = round(likely, 2)
    d["possible_threshold"] = round(possible, 2)
    summary = {"n": len(y), "positives": sum(y),
               "weights": list(zip(names, [c.weight for c in profile.concepts], pts)),
               "likely": d["likely_threshold"], "possible": d["possible_threshold"],
               "youden": best}
    return d, summary
