"""F4 evidence: the synthetic design of the audit probe p9; prints how intervals are reported.
Usage: python f4_repro.py <accio root>."""

import sys, os, json, random, inspect, warnings
TREE = os.path.abspath(sys.argv[1]); sys.path[:0] = [TREE]
warnings.simplefilter("ignore")
from accio.engine import Result
from accio import research as rs
SC = {"Likely": 9, "Possible": 2, "Unlikely": 0}
rng = random.Random(7); res = []
for i in range(120):
    cls = rng.choices(["Likely", "Possible", "Unlikely"], [1, 2, 6])[0]
    res.append(Result(report_id=f"s{i}", source=f"s{i}", text="t", score=SC[cls] + rng.random(), classification=cls,
                      requirement_met=True, found={}, hits=[], meta={"MRN": f"M{i:04d}"}))
POL = "exclude_confirmed"; per = {"Likely": 8, "Possible": 8, "Unlikely": 12}
sample = rs.review_sample(res, per, seed=3, unit="patient", policy=POL)
design = rs.sampling_design(res, sample, per, 3, "patient", POL)
truth = {rs.patient_key(r): (r.classification == "Likely" or (r.classification == "Possible" and rng.random() < .5)
                             or rng.random() < .05) for r in sample}
# --- F4 evidence (1.8.8): how intervals are REPORTED (values are unchanged between versions) ---
import accio  # noqa: E402
from accio import export as ex  # noqa: E402
tests = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tests")
sys.path.insert(0, tests)
from test_agreement_187 import pairs  # noqa: E402
print("Accio", accio.__version__, "tree:", os.path.basename(TREE))
prov = rs.provenance(design, res, POL, truth, design["Design ID"])
v = rs.validate(res, truth, "MRN", POL, rs.DESIGN_ACCIO, prov, weighting=rs.DESIGN_WEIGHTED)
st = v.get("strict_w_status", {})
for k in ("Sensitivity", "Specificity"):
    print(f"Weighted {k:11}:", ex._pct(v["strict_w"][k], st.get(k, "")) if st else ex._pct(v["strict_w"][k]))
for name, spec in (("perfect agreement, n=20", (("P", "P", 10), ("N", "N", 10))),
                   ("reviewer 2 always positive", (("P", "P", 10), ("N", "P", 10)))):
    ag = rs.rater_agreement(*pairs(*spec))
    s = ag.get("interval status", {}).get("3-category kappa", "")
    print(f"Kappa, {name}:", ex._fmt_ci(ag["3-category kappa"], s) if "interval status" in ag
          else ex._fmt_ci(ag["3-category kappa"]))
