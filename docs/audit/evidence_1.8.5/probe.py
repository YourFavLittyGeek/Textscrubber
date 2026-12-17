# Run from this folder with the repository on sys.path (replace REPO with the checkout path). Synthetic data only.
import sys, os, zipfile, re
sys.path.insert(0, "REPO")
from pathlib import Path
from openpyxl import load_workbook
from accio.engine import Result
from accio.export import export_review, ReviewExportError
from accio.research import *
from accio.research import norm_id
T = Path("out"); T.mkdir(exist_ok=True)
S = {"Likely": 9, "Possible": 2, "Unlikely": 0}
def R(src, mrn, cls, date="", text=None, **meta):
    m = {k.replace("_", " "): v for k, v in meta.items()}
    if mrn: m["MRN"] = mrn
    if date: m["Report date"] = date
    m.setdefault("Accession", "ACC" + src)
    return Result(report_id=src, source=src, text=text or f"text of {src}", score=S[cls], classification=cls,
                  requirement_met=True, found={}, hits=[], meta=m)
def coh():
    return [R("a1","MRN111","Likely","2025-06-01"), R("a2","MRN111","Unlikely","2025-01-01"),
            R("b1","MRN222","Possible","2025-02-01"), R("c1","MRN333","Unlikely","2025-03-03"),
            R("d1","","Likely","2025-01-01"), R("e1","MRN444","Likely","2025-04-04")]
POL="exclude_confirmed"
def mk(res, picks, name, **kw):
    by={r.source:r for r in res}; s=[by[p] for p in picks]
    per={c:sum(r.classification==c for r in s) for c in S}
    d=sampling_design(res,s,per,1,"patient",POL)
    return s,d,export_review(s,T/name,d,res,POL,**kw)
def P(*a): print(*a)

P("== F-A wrong key file: labels re-assigned to other patients")
res=coh()
s1,d1,(w1,k1)=mk(res,["a1","b1"],"A.xlsx")          # RV-0001=MRN111, RV-0002=MRN222
s2,d2,(w2,k2)=mk(res,["e1","c1"],"B.xlsx")          # RV-0001=MRN444, RV-0002=MRN333
labels={"RV-0001":True,"RV-0002":False}            # reviewer answered workbook A
wrong=read_design(k2)
tr=translate_labels(labels,wrong)
P(" translated with B's key:",tr)
prov=provenance(wrong,res,POL,tr,d1["Design ID"])
v=validate(res,tr,REVIEW_ID,POL,DESIGN_ACCIO,prov)
P(" verified:",prov["verified"],prov["reasons"]," matched:",v["matched"]," strict:",v["strict"]["TP"],v["strict"]["FP"],v["strict"]["FN"],v["strict"]["TN"])

P("== F-B sample not equal to design sampled list / duplicate patient in sample")
by={r.source:r for r in res}
d=sampling_design(res,[by["a1"],by["b1"]],{"Likely":1,"Possible":1},1,"patient",POL)
try:
    w,k=export_review([by["c1"],by["e1"]],T/"C.xlsx",d,res,POL); P(" exported other sample under design",d["Design ID"],"sampled=",d["sampled"])
except ReviewExportError as e: P(" refused:",e)
try:
    w,k=export_review([by["a1"],by["a2"]],T/"D.xlsx",d,res,POL)
    cw=read_design(k)["crosswalk"]; P(" duplicate patient exported; crosswalk:",cw)
except ReviewExportError as e: P(" refused:",e)

P("== F-C mixed code + MRN labels for the same patient")
dA=read_design(k1)
lab,_=collect_labels([("RV-0001","1"),("MRN111","0")])
P(" collect:",lab," translated:",translate_labels(lab,dA))

P("== F-D partial write: key path blocked")
os.makedirs(T/"E - Accio key (do not share).xlsx",exist_ok=True)
try: mk(res,["a1","b1"],"E.xlsx")
except Exception as e: P(" error:",type(e).__name__, "| reviewer workbook left behind:",(T/"E.xlsx").exists())
P(" key overwrite silently? rerun A:")
st=os.stat(k1).st_mtime_ns; mk(res,["c1"],"A.xlsx"); P("  key replaced:",os.stat(k1).st_mtime_ns!=st)

P("== F-E indeterminate vs missing in validate output")
s,d,(w,k)=mk(res,["a1","b1","c1"],"F.xlsx")
dd=read_design(k)
lab,info=collect_labels([("RV-0001","1"),("RV-0002","I"),("RV-0003","0")])
tr=translate_labels(lab,dd); prov=provenance(dd,res,POL,tr,d["Design ID"])
v=validate(res,tr,REVIEW_ID,POL,DESIGN_ACCIO,prov)
P(" info:",info," weighted:",v["weighted"]," warnings:",[x for x in v["warnings"] if "label" in x], " prov info:",prov["info"])
P(" any 'indeterminate' key in validate output:", any("indetermin" in str(x).lower() for x in v.keys()) or "indetermin" in str(v.get("warnings")).lower())

P("== F-F privacy scan of reviewer workbook (all XML parts)")
res2=[R("x1","MRN98765","Likely","2025-01-02",text="John Smith DOB 01/02/1960 MRN 98765 phone 555-123-4567, 12 Oak St. Findings: microbleeds.",Exam="MRI brain",Accession="ACC-777"),
      R("x2","MRN98765","Unlikely","2025-03-02",text="=HYPERLINK(\"http://x\") normal")]
s,d,(w,k)=mk(res2,["x1"],"G.xlsx")
z=zipfile.ZipFile(w); allx="".join(z.read(n).decode("utf8","ignore") for n in z.namelist())
for needle in ["MRN98765","ACC-777","x1","x2","Likely","Score","John Smith","98765","555-123-4567","Oak St"]:
    P(f"  {needle!r} in reviewer workbook XML:", needle in allx)
P("  parts:",z.namelist())
P("  sheet states:",[(ws.title,ws.sheet_state) for ws in load_workbook(w).worksheets]," defined names:",list(load_workbook(w).defined_names.keys()) if hasattr(load_workbook(w).defined_names,'keys') else load_workbook(w).defined_names)
P("  formula cell types:",[c.data_type for r_ in load_workbook(w)["Reports"].iter_rows(min_row=2) for c in r_ if isinstance(c.value,str) and c.value.startswith("=")])
s,d,(w,k)=mk(res2,["x1"],"H.xlsx",deid=True)
txt=[r[7] for r in load_workbook(w)["Reports"].iter_rows(min_row=2,values_only=True)]
P("  deid text:",txt)

P("== F-G dates: mixed formats in one patient")
res3=[R("m1","P9","Unlikely","2025-01-15"),R("m2","P9","Unlikely","15/03/2025"),R("m3","P9","Unlikely","03/15/2025"),
      R("m4","P9","Unlikely","04/05/2025"),R("m5","P9","Unlikely","45678"),R("m6","P9","Unlikely","2025-02-01T23:30:00+05:00"),
      R("m7","P9","Unlikely","2025-02-30"),R("m8","P9","Unlikely","")]
s,d,(w,k)=mk(res3,["m1"],"I.xlsx")
P(" patient row:",list(load_workbook(w)["Patient labels"].iter_rows(min_row=2,values_only=True))[0][:6])
P(" report order:",[(r[3],r[4],r[5]) for r in load_workbook(w)["Reports"].iter_rows(min_row=2,values_only=True)])
from accio.dates import date_key
P(" date_key 15/03 vs 03/15 both read:",date_key("15/03/2025"),date_key("03/15/2025"),"serial:",date_key("45678"))
