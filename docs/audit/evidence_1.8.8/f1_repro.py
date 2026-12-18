"""F1 before/after: runs unchanged against any Accio tree (1.8.7 or 1.8.8).  Usage: python f1_repro.py TREE
Synthetic data; asymmetric labels P, N, I, P, N.  The workbook identity is read from the saved sheet exactly as the
GUI does (Design ID, digest, and on 1.8.8 the row-integrity version and (Review ID, row check) of every row)."""
import os, shutil, sys, tempfile, warnings
for _v in ("ACCIO_DATA_DIR", "ACCIO_KEYS_DIR"): os.environ.setdefault(_v, tempfile.mkdtemp())  # isolate from real folders
TREE = os.path.abspath(sys.argv[1]); sys.path[:0] = [TREE, os.path.join(TREE, "tests")]
warnings.simplefilter("ignore")
from openpyxl import load_workbook
import accio
from accio import export as ex, research as rs
from test_integrity_186 import cohort, design_for, POL
TRUTH = {"M111": "P", "M222": "N", "M333": "I", "M444": "P", "(NO MRN) N1": "N"}
VAL = {"P": 1, "N": 0, "I": "I"}
print("accio", accio.__version__, "|", TREE)
T = tempfile.mkdtemp(); res = cohort(); s, d = design_for(res, ["a1", "b1", "c1", "e1", "n1"])
w, k = ex.export_review(s, os.path.join(T, "R.xlsx"), d, res, POL); kd = rs.read_design(k); cw = kd["crosswalk"]

def reviewed(name):
    p = os.path.join(T, name); shutil.copy(w, p); wb = load_workbook(p); ws = wb["Patient labels"]
    h = [c.value for c in ws[1]]; ii = h.index("Review ID"); li = h.index(next(x for x in h if str(x).startswith("Patient-level")))
    for row in ws.iter_rows(min_row=2):
        row[li].value = VAL[TRUTH[cw[row[ii].value.upper()].upper()]]
    wb.save(p); return p, ii, li

def info_of(p):
    wb = load_workbook(p); about = {r[0]: r[1] for r in wb["About"].iter_rows(values_only=True)}
    ws = wb["Patient labels"]; h = [c.value for c in ws[1]]; ii = h.index("Review ID")
    ti = next((i for i, x in enumerate(h) if str(x or "").lower().startswith("row check")), None)
    rows = [(str(r[ii]), (str(r[ti] or "") if ti is not None else None)) for r in ws.iter_rows(min_row=2, values_only=True)]
    out = {"Design ID": about.get("Design ID"), "Mapping digest": about.get("Mapping digest"), "ids": [a for a, _ in rows]}
    if hasattr(rs, "ROW_INTEGRITY"):
        out.update({"rows": rows, rs.ROW_INTEGRITY: str(about.get(rs.ROW_INTEGRITY) or "")})
    if hasattr(rs, "COPY_ID"):              # 1.8.8 F2: reviewer copy identity from the About sheet
        out.update({rs.COPY_ID: str(about.get(rs.COPY_ID) or ""), rs.REVIEWER: str(about.get(rs.REVIEWER) or "")})
    return out

def run(name, op):
    p, ii, li = reviewed(name + ".xlsx"); wb = load_workbook(p); ws = wb["Patient labels"]; op(ws, ii, li); wb.save(p)
    wb = load_workbook(p); ws = wb["Patient labels"]
    st = rs.collect_label_states((r[ii], r[li]) for r in ws.iter_rows(min_row=2, values_only=True))
    try:
        tr = rs.translate_states(st, kd, info_of(p))
    except rs.KeyMismatchError as e:
        print(f"  {name:34s} REFUSED: {str(e)[:100]}"); return
    got = {x.upper(): ("P" if v else "N") for x, v in tr["labels"].items()}; got.update({x.upper(): "I" for x in tr["indeterminate"]})
    wrong = sorted(x for x in TRUTH if got.get(x) != TRUTH[x])
    print(f"  {name:34s} ACCEPTED: {len(wrong)} of 5 patients carry another patient's label {wrong if wrong else ''}")

def col(ws, j): return [ws.cell(row=i, column=j + 1).value for i in range(2, ws.max_row + 1)]
def setcol(ws, j, v):
    for i, x in enumerate(v, 2): ws.cell(row=i, column=j + 1).value = x
def id_sort(ws, ii, li): setcol(ws, ii, sorted(col(ws, ii), reverse=True))
def id_swap(ws, ii, li):
    v = col(ws, ii); v[0], v[1] = v[1], v[0]; setcol(ws, ii, v)
def row_sort(ws, ii, li):
    rows = sorted(([c.value for c in r] for r in ws.iter_rows(min_row=2)), key=lambda v: v[ii], reverse=True)
    for r, v in zip(ws.iter_rows(min_row=2), rows):
        for c, x in zip(r, v): c.value = x
run("unchanged", lambda *a: None)
run("whole rows sorted", row_sort)
run("Review ID column sorted alone", id_sort)
run("two Review IDs swapped", id_swap)
shutil.rmtree(T)
