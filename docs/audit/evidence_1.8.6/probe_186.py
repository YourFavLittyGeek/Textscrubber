# Post-fix probe for H1 (synthetic data). Replace REPO with the checkout path; run from this folder.
import sys; sys.path.insert(0,"REPO")
exec(open("../evidence_1.8.5/probe.py").read().split('P("== F-A')[0])
from accio.research import translate_verified, KeyMismatchError, MAPPING_DIGEST
def info(w):
    wb=load_workbook(w); a={r[0]:r[1] for r in wb["About"].iter_rows(values_only=True)}
    return {"Design ID":a["Design ID"],MAPPING_DIGEST:a[MAPPING_DIGEST],"ids":[r[1] for r in wb["Patient labels"].iter_rows(min_row=2,values_only=True)]}
res=coh()
s1,d1,(w1,k1)=mk(res,["a1","b1"],"A2.xlsx"); s2,d2,(w2,k2)=mk(res,["e1","c1"],"B2.xlsx")
try: print("H1 wrong key:", translate_verified({"RV-0001":True,"RV-0002":False},read_design(k2),info(w1)))
except KeyMismatchError as e: print("H1 wrong key REFUSED:",e)
print("H1 right key:", translate_verified({"RV-0001":True,"RV-0002":False},read_design(k1),info(w1)))
