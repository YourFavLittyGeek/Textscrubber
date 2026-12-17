# Run from this folder with the repository on sys.path (replace REPO with the checkout path). Synthetic data only.
import sys; sys.path.insert(0,"REPO")
exec(open("probe.py").read().split('P("== F-A')[0])
c=[R("p1a","P1","Unlikely","2025-01-01"),R("p1b","P1","Likely","2025-02-01"),
   R("p2a","P2","Possible","2025-01-01"),R("p2b","P2","Likely","2025-01-02",Duplicate="Exact duplicate: p2a"),
   R("p3a","P3","Unlikely","2025-01-01"),R("p3b","P3","Likely","2025-01-03",Extraction_status="partially extracted (2 of 3 pages)"),
   R("p4a","P4","Unlikely","2025-01-01"),R("p4b","P4","Possible","2025-01-05",Duplicate_check="Same text, other date: p4a"),
   R("n1","","Likely"),R("n2","","Unlikely"),R("n3","","Unlikely"),R("p5","P5","Likely"),R("p6","P6","Unlikely")]
for pol in ("exclude_confirmed","exclude_confirmed_and_suspected","include_all"):
    print(pol, cohort_counts(c,"patient",pol), "reports:", cohort_counts(c,"report",pol))
by={r.source:r for r in c}
s=[by[x] for x in ("p1b","n1","p2a","p3a","n2")]
d=sampling_design(c,s,{"Likely":2,"Possible":1,"Unlikely":2},1,"patient",POL)
print("strata:",[(r["Stratum (Accio class)"],r["Eligible"],r["Sampled"],r["Sampling weight"]) for r in d["strata"]])
w,k=export_review(s,T/"hand.xlsx",d,c,POL)
print("reports shown per patient:",[r[2] for r in load_workbook(w)["Patient labels"].iter_rows(min_row=2,values_only=True)])
dd=read_design(k)
code={v:k_ for k_,v in dd["crosswalk"].items()}
def run(truth):
    lab,info=collect_labels((code[m],t) for m,t in truth.items())
    tr=translate_labels(lab,dd); prov=provenance(dd,c,POL,tr,d["Design ID"])
    return info, validate(c,tr,REVIEW_ID,POL,DESIGN_ACCIO,prov)
info,v=run({"P1":1,"(no MRN) n1":0,"P2":1,"P3":"I","(no MRN) n2":0})
print("with I:",info,"weighted",v["weighted"],v.get("weighted_note"))
info,v=run({"P1":1,"(no MRN) n1":0,"P2":1,"P3":0,"(no MRN) n2":0})
print("complete: weighted",v["weighted"],"weights",v.get("weights"))
for o in ("strict_w","lenient_w"):
    print(o,{k_:round(v[o][k_][0],4) for k_ in ("Sensitivity","Specificity","PPV")})
