# The five 1.8.7 defects, run unchanged against 1.8.6 (cb22b8f) and 1.8.7. Synthetic data only.
# Usage: python repro.py REPO_PATH   (each section reports exceptions instead of stopping)
import sys, os, tempfile, pathlib
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else "../../..")
from openpyxl import load_workbook
import openpyxl
from accio.engine import Result
from accio.export import export_review
import warnings; warnings.simplefilter('ignore')
from accio.research import (DESIGN_ACCIO, MAPPING_DIGEST, REVIEW_ID, collect_labels, inter_rater, provenance,
                            read_design, sampling_design, translate_labels, translate_verified, validate)
import accio; print('accio', accio.__version__)
from accio.deid import deidentify
S = {"Likely": 9, "Possible": 2, "Unlikely": 0}
def R(src, mrn, cls, date=""):
    m = {"MRN": mrn} if mrn else {}
    if date: m["Report date"] = date
    return Result(report_id=src, source=src, text="t " + src, score=S[cls], classification=cls,
                  requirement_met=True, found={}, hits=[], meta=m)
res = [R("a1", "M1", "Likely", "2025-01-01"), R("b1", "M2", "Possible"), R("c1", "M3", "Unlikely"), R("e1", "M4", "Likely")]
T = pathlib.Path(tempfile.mkdtemp())
def mk(picks, name):
    by = {r.source: r for r in res}; s = [by[p] for p in picks]
    d = sampling_design(res, s, {c: sum(r.classification == c for r in s) for c in S}, 1, "patient", "exclude_confirmed")
    return s, d, export_review(s, T / name, d, res, "exclude_confirmed")
def info(w):
    wb = load_workbook(w); a = {r[0]: r[1] for r in wb["About"].iter_rows(values_only=True)}
    return {"Design ID": a["Design ID"], MAPPING_DIGEST: a[MAPPING_DIGEST],
            "ids": [r[1] for r in wb["Patient labels"].iter_rows(min_row=2, values_only=True)]}

print("== M6: key write fails after the workbook was written")
real = openpyxl.Workbook.save
def failing(self, p):
    if "Accio key" in str(p) or os.path.basename(str(p)) == "key.xlsx": raise OSError(28, "No space left on device (simulated)")
    return real(self, p)
openpyxl.Workbook.save = failing
try: mk(["a1", "b1"], "M6.xlsx")
except Exception as e: print(" error:", type(e).__name__, e)
openpyxl.Workbook.save = real
print(" reviewer workbook without key left behind:", (T / "M6.xlsx").exists(), "| key exists:", (T / "M6 - Accio key (do not share).xlsx").exists())
s, d, (w, k) = mk(["a1", "b1"], "OW.xlsx"); m0 = os.stat(k).st_mtime_ns
try: mk(["c1", "e1"], "OW.xlsx")
except Exception as e: print(" re-export refused:", type(e).__name__, str(e)[:90])
print(" existing key silently overwritten:", os.stat(k).st_mtime_ns != m0)

print("== Second rater: coded workbooks compare nothing")
s, d, (w, k) = mk(["a1", "b1", "c1"], "IR.xlsx")
code = {v: c for c, v in read_design(k)["crosswalk"].items()}
l1 = translate_verified({code["M1"]: True, code["M2"]: False, code["M3"]: False}, read_design(k), info(w))
l2 = {code["M1"]: True, code["M2"]: False, code["M3"]: True}        # second workbook as the GUI passes it
print(" inter_rater (1.8.6 path, untranslated reviewer 2):", {x: y for x, y in inter_rater(res, l1, l2, REVIEW_ID).items() if x in ("n", "Reviewer 1 vs Reviewer 2")})
try:
    from accio.research import collect_label_states, translate_states, rater_agreement
    s2 = translate_states(collect_label_states(l2.items()), read_design(k), info(w))
    s1 = collect_label_states([(c, v) for c, v in {code["M1"]: True, code["M2"]: False, code["M3"]: False}.items()])
    s1 = translate_states(s1, read_design(k), info(w))
    ag = rater_agreement(s1, s2, read_design(k)["sampled"])
    print(" 1.8.7 verified comparison: units", ag["units"], "| both answered", ag["3-category n"], "| binary kappa", round(ag["binary kappa"][0], 3))
except ImportError as e: print(" 1.8.7 API not present:", e)

print("== M3: indeterminate reported as 'no label'")
lab, inf = collect_labels([(code["M1"], "1"), (code["M2"], "I"), (code["M3"], "0")])
tl = translate_verified(lab, read_design(k), info(w))
try:
    from accio.research import collect_label_states, translate_states
    st = translate_states(collect_label_states([(code["M1"], "1"), (code["M2"], "I"), (code["M3"], "0")]), read_design(k), info(w))
    v = validate(res, tl, REVIEW_ID, "exclude_confirmed", DESIGN_ACCIO, provenance(read_design(k), res, "exclude_confirmed", tl, d["Design ID"], st), states=st)
    print(" label counts:", v["label counts"])
except ImportError:
    v = validate(res, tl, REVIEW_ID, "exclude_confirmed", DESIGN_ACCIO, provenance(read_design(k), res, "exclude_confirmed", tl, d["Design ID"]))
print(" collect_labels info:", inf)
print(" label warnings:", [x for x in v["warnings"] if "label" in x], "| weighted_note:", v.get("weighted_note"))
print(" 'indeterminate' anywhere in validate output:", "indetermin" in repr(v).lower())

print("== M5: de-identification")
for t in ["John Smith was seen.", "MRN 98765", "MRN: 4521", "Acc# A12345", "Lives at 12 Oak Street, Springfield",
          "Springfield, IL 62704", "DOB 01/02/1960", "Aneurysm 7 mm measured 2024-03-01, previously 5 mm on 2023-01-01."]:
    try:
        from accio.deid import deidentify_for_review  # noqa: F401
        extra = deidentify(t, keep_dates=True)[0]
    except (ImportError, TypeError):
        extra = "(no review mode)"
    print(f"  {t!r:70} -> {deidentify(t)[0]!r} | review mode: {extra!r}")

print("== Legacy translate_labels: wrong key re-assigns labels")
s2, d2, (w2, k2) = mk(["e1", "c1", "a1"], "OTHER.xlsx")
try: print(" translate_labels(codes of IR.xlsx, key of OTHER):", translate_labels({"RV-0001": True, "RV-0002": False}, read_design(k2)))
except Exception as e: print(" translate_labels refused:", type(e).__name__, str(e)[:100])
