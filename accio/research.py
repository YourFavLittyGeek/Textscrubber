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
def patient_rollup(results):
    """One row per patient (MRN): highest class across all their reports."""
    by = defaultdict(list)
    for r in results:
        by[r.meta.get("MRN") or r.report_id].append(r)
    rows = []
    for mrn, rs in by.items():
        best = max(rs, key=lambda r: (RANK[r.classification], r.score))
        dated = sorted(rs, key=lambda r: r.meta.get("Report date", ""))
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


def match_labels(results, labels, key):
    """labels: {key_value: bool}. key: 'MRN' or 'Accession'. Returns list of (result, truth)."""
    out = []
    for r in results:
        k = (r.meta.get(key) or (r.report_id if key == "MRN" else "")).strip()
        if k in labels:
            out.append((r, labels[k]))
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
    return {"matched": len(matched), "labels": len(labels), "strict": strict, "lenient": lenient,
            "curve": curve, "errors": errors, "key": key}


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
