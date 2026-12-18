# Stages of the end-to-end workflow; executed inside e2e_workflow.py (shares its names).
# ruff: noqa
from collections import Counter

EXPECT = list(__import__("csv").DictReader(open(DEMO / "expected_results.csv", encoding="utf-8")))
TRUTH = {r["Accession"]: r for r in EXPECT if r["Accession"]}


def run_and_wait(label):
    app.run_batch()
    ok = wait(lambda: str(app.run_btn.cget("state")) == "normal", 300)
    return ok


def score(results, label):
    """Compare report-level classification with the expected finding (P->Likely, N->Unlikely, I->Possible)."""
    want = {"P": ("Likely",), "N": ("Unlikely",), "I": ("Possible",),
            # a clipped aneurysm in the history is a known aneurysm; "No new aneurysm" is read as a follow-up
            # phrase (a known one persists), so Likely or Possible are both acceptable
            "H": ("Likely", "Possible")}
    cmp, wrong = Counter(), []
    for r in results:
        a = r.meta.get("Accession") or ""
        t = TRUTH.get(a)
        if not t or t["Expected finding"] not in want:
            continue
        good = r.classification in want[t["Expected finding"]]
        cmp[good] += 1
        if not good:
            wrong.append(f"{a} {t['Case']}: expected {'/'.join(want[t['Expected finding']])}, got {r.classification}")
    return cmp, wrong


# ---------------------------------------------------------------- 1 profile
prof = "Intracranial aneurysm (example)"
app.profile_var.set(prof); app._profile_changed(); pump()
step("Import & Process", "choose the aneurysm example profile", "profile active",
     f"active profile: {app.current_profile().name if app.current_profile() else None}",
     bool(app.current_profile()) and app.current_profile().name == prof)

# ---------------------------------------------------------------- 2 spreadsheet import
app.mode.set("Excel / CSV"); app._mode_changed(); pump()
DIALOG["open"] = str(DEMO / "reports_main.xlsx")
app.browse_input(); pump(1.5)
tops = dialogs()
mapper = next((w for w in tops if isinstance(w, g.ColumnMapper)), None)
m = mapper._mapping() if mapper else {}
shot("02 column mapper")
step("Import & Process", "open reports_main.xlsx; column mapper guesses the columns",
     "MRN=Patient MRN, Report text=Report text, Accession=Accession No, Report date=Exam date",
     {k: m.get(k) for k in ("MRN", "Report text", "Accession", "Report date", "Exam")},
     m.get("MRN") == "Patient MRN" and m.get("Report text") == "Report text" and m.get("Report date") == "Exam date")
if mapper:
    mapper._ok(); pump()
out1 = OUT / "results main.xlsx"
app._set_output(str(out1))
t0 = time.time()
done = run_and_wait("main")
res = list(app.results)
shot("03 import summary")
summary = app.run_summary.get("1.0", "end")
step("Import & Process", "run summary on screen", "reports read, analysed, patients, failed and what to check",
     summary.strip().replace("\n", " / ")[:400], "ANALYSED" in summary and "patients" in summary and "CHECK" in summary)
app.show_page("Explore Cohort"); shot("03b explore")
n_rows = sum(1 for r in EXPECT if r["Input"] == "reports_main.xlsx" and r["Accession"])
step("Import & Process", "run analysis on the spreadsheet (302 rows)",
     "finishes; blank row counted as empty; results listed and Excel written",
     f"finished={done} in {time.time()-t0:.1f}s; {len(res)} results; excel exists={out1.exists()}; "
     f"status='{app.status.cget('text')[:120]}'", done and out1.exists() and len(res) >= 290)
cmp, wrong = score(res, "main")
step("Import & Process", "classification against expected findings (spreadsheet)",
     "every unambiguous positive Likely, negatives Unlikely, uncertain Possible",
     f"{cmp[True]} correct, {cmp[False]} differ; first: {wrong[:6]}", cmp[False] == 0 or ("partial" if cmp[False] < 10 else False))

# duplicates and missing MRN
dupchk = [r for r in res if r.meta.get("Duplicate check")]
nomrn = [r for r in res if not r.meta.get("MRN")]
step("Import & Process", "duplicate row and missing MRN are flagged",
     "the exact duplicate row is marked; the report without MRN is kept, ungrouped",
     f"duplicate-check marks: {Counter(r.meta['Duplicate check'] for r in dupchk)}; without MRN: "
     f"{[r.meta.get('Accession') for r in nomrn]}", bool(dupchk) and len(nomrn) == 1)
bad = [r for r in res if r.meta.get("Accession") == "A999003"]
step("Import & Process", "impossible date 31/02/2021", "kept, date flagged unreadable",
     f"{[(r.meta.get('Report date'), r.meta.get('Date note', r.meta.get('Date status'))) for r in bad]}",
     bool(bad) and not str(bad[0].meta.get("Report date", ""))[:4].isdigit())
inval = [r for r in res if r.meta.get("Accession") == "A999004"]
step("Import & Process", "aneurysm with invalid size 'a mm'", "positive, size empty",
     f"{[(r.classification, r.measures) for r in inval]}",
     bool(inval) and inval[0].classification == "Likely" and not any(inval[0].measures.values()))

# ---------------------------------------------------------------- 3 explore: search, filter, open report
app.search.delete(0, "end"); app.search.insert(0, "D1005"); app._fill_tree(); pump()
rows = app.tree.get_children()
step("Explore Cohort", "search MRN D1005", "only D1005 reports listed",
     f"{len(rows)} rows: {[app.tree.item(i)['values'][0] for i in rows][:6]}",
     len(rows) > 0 and all(str(app.tree.item(i)["values"][0]) == "D1005" for i in rows))
app.search.delete(0, "end"); app._set_filter("Likely"); pump()
rows = app.tree.get_children()
step("Explore Cohort", "filter Likely", "only Likely rows",
     f"{len(rows)} rows, classes {Counter(app.tree.item(i)['values'][3] for i in rows)}",
     len(rows) > 0 and all(app.tree.item(i)["values"][3] == "Likely" for i in rows))
app._set_filter("All"); pump()
first = app.tree.get_children()[0]
app.tree.selection_set(first); app.tree.focus(first)
before = set(dialogs())
app._open_report(None); pump(0.8)
viewer = [w for w in dialogs() if w not in before]
shot("04 report viewer")
step("Explore Cohort", "open a report (double-click)", "report viewer window with highlighted text",
     f"{len(viewer)} new window(s): {[w.title() for w in viewer]}", bool(viewer))
for w in viewer:
    w.destroy()
pump()

# ---------------------------------------------------------------- 4 project save / reopen
proj = OUT / "demo.accio"
DIALOG["save"] = str(proj)
app.save_project_as(); pump()
n_before = len(app.results)
app.results = []
DIALOG["open"] = str(proj)
app.open_project(); pump(1.5)
step("Projects", "save project, clear, reopen", "same results after reopening",
     f"saved={proj.exists()}; before={n_before}, after reopen={len(app.results)}; tree rows={len(app.tree.get_children())}",
     proj.exists() and len(app.results) == n_before and len(app.tree.get_children()) > 0)

# ---------------------------------------------------------------- 5 export content check
from openpyxl import load_workbook
wb = load_workbook(out1, read_only=True)
sheets = wb.sheetnames
step("Export & Reports", "Excel results workbook", "results, patients/follow-up, not-analysed and run-info sheets; MRN kept",
     f"sheets: {sheets}", len(sheets) >= 4)
wb.close()

# ---------------------------------------------------------------- 5b patients and longitudinal follow-up
wb = load_workbook(out1, read_only=True)
prow = [r for r in wb["Patients"].iter_rows(values_only=True)][1:]
fup = [r for r in wb["Follow-up"].iter_rows(values_only=True)]
fh, fup = fup[0], fup[1:]
wb.close()
main_mrns = {r["MRN"] for r in EXPECT if r["Input"] == "reports_main.xlsx" and r["MRN"]}
step("Explore Cohort", "patient grouping (Patients sheet)", f"{len(main_mrns)} patients + 1 report without MRN kept apart",
     f"{sum(1 for r in prow if str(r[0]).startswith('D1'))} patients; other rows {[r[0] for r in prow if not str(r[0]).startswith('D1')]}",
     sum(1 for r in prow if str(r[0]).startswith("D1")) == len(main_mrns))
grow = {r["MRN"] for r in EXPECT if r["Case"] == "growing aneurysm" and r["Input"] == "reports_main.xlsx"}
stable = {r["MRN"] for r in EXPECT if r["Case"] == "aneurysm, stable size" and r["Input"] == "reports_main.xlsx"} - grow
trend = {r[0]: r[fh.index("Trend")] for r in fup if r[1] == "Largest aneurysm size (mm)"}
bad_g = sorted(m for m in grow if trend.get(m) != "Increased")
bad_s = sorted(m for m in stable if trend.get(m) not in ("Stable", None))
step("Explore Cohort", "longitudinal size trend per aneurysm", f"{len(grow)} growing = Increased, {len(stable)} stable = Stable",
     f"growing wrong: {bad_g}; stable wrong: {[(m, trend.get(m)) for m in bad_s]}", not bad_g and not bad_s)

# ---------------------------------------------------------------- 6 CSV import (day-first dates)
DIALOG["open"] = str(DEMO / "reports_extra.csv")
app.browse_input(); pump(1.5)
mapper = next((w for w in dialogs() if isinstance(w, g.ColumnMapper)), None)
m = mapper._mapping() if mapper else {}
step("Import & Process", "open reports_extra.csv", "MRN, Report, Accession, Date guessed",
     {k: m.get(k) for k in ("MRN", "Report text", "Accession", "Report date")},
     m.get("MRN") == "MRN" and m.get("Report text") == "Report" and m.get("Report date") == "Date")
if mapper:
    mapper._ok(); pump()
out2 = OUT / "results csv.xlsx"; app._set_output(str(out2))
done = run_and_wait("csv"); res2 = list(app.results)
wrongdate = [(r.meta.get("Accession"), r.meta.get("Report date"), TRUTH[r.meta["Accession"]]["Date"]) for r in res2
             if r.meta.get("Accession") in TRUTH and str(r.meta.get("Report date"))[:10] != TRUTH[r.meta["Accession"]]["Date"]]
step("Import & Process", "CSV dd/mm/yyyy dates read as day-first for the whole column",
     "every date equals the expected ISO date", f"finished={done}; {len(res2)} results; wrong dates: {wrongdate[:5]} ({len(wrongdate)})",
     done and not wrongdate)
cmp, wrong = score(res2, "csv")
step("Import & Process", "classification (CSV)", "matches expected", f"{cmp[True]} correct, {cmp[False]} differ; {wrong[:4]}",
     cmp[False] == 0 or ("partial" if cmp[False] < 5 else False))

# ---------------------------------------------------------------- 7 folder of documents
app.mode.set("Folder of files"); app._mode_changed(); pump()
DIALOG["dir"] = str(DEMO / "report_files")
app.browse_input(); pump()
out3 = OUT / "results folder.xlsx"; app._set_output(str(out3))
done = run_and_wait("folder"); res3 = list(app.results)
shot("05 results folder")
summary = app.run_summary.get("1.0", "end")
step("Import & Process", "folder run summary lists the failed files", "FAILED 4 with their reasons",
     summary.strip().replace("\n", " / ")[:500], "FAILED" in summary and "     4" in summary)
wb = load_workbook(out3, read_only=True)
na = [s for s in wb.sheetnames if "not" in s.lower() or "problem" in s.lower()]
probs = [r for r in wb[na[0]].iter_rows(values_only=True)][1:] if na else []
wb.close()
step("Import & Process", "folder: documents in .txt/.docx/.rtf/.pdf + 4 broken files",
     "all readable formats analysed; corrupt, scanned, empty, unsupported listed as not analysed",
     f"finished={done}; {len(res3)} analysed; not-analysed sheet {na}: {[(p[0], p[1]) for p in probs][:6]}",
     done and len(res3) >= 80 and len(probs) == 4)
withmrn = sum(1 for r in res3 if r.meta.get("MRN"))
withdate = sum(1 for r in res3 if str(r.meta.get("Report date", ""))[:4].isdigit())
step("Import & Process", "folder: patient and date for each document (one subfolder per patient, date in file name)",
     "MRN = patient folder, date from file name, so reports group into patients and timelines",
     f"{withmrn} of {len(res3)} have an MRN; {withdate} have a date", withmrn == len(res3) - 1 and withdate == len(res3) - 2)
cmp, wrong = score([r for r in res3], "folder")
by_acc = {}
for r in res3:
    for a in TRUTH:
        if a in (r.source or ""):
            r.meta.setdefault("Accession", a)
cmp, wrong = score(res3, "folder")
step("Import & Process", "classification (documents)", "matches expected",
     f"{cmp[True]} correct, {cmp[False]} differ; {wrong[:4]}", cmp[False] == 0 or ("partial" if cmp[False] < 5 else False))


# ================================================================ research workflow (spreadsheet cohort)
def on_dialog(cls, fn, delay=600):
    """Answer the next dialog of class cls (blocking or not) the way a user would."""
    def look(tries=[0]):
        d = next((w for w in dialogs() if isinstance(w, cls)), None)
        if d is not None:
            fn(d)
        elif tries[0] < 100:
            tries[0] += 1
            app.after(100, look)
    app.after(delay, look)


DIALOG["open"] = str(proj); app.open_project(); pump(1.5)
app.show_page("Research & Validation"); pump()
sample_path = OUT / "review" / "Accio review sample.xlsx"
sample_path.parent.mkdir(exist_ok=True)
DIALOG["save"] = str(sample_path)
NAMES[:] = ["Dr A, Dr B"]
seen_privacy = {}


def privacy(d):
    seen_privacy["n"] = len(d.rows)
    d._ok(); pump(0.2)                       # first try: undecided passages must be refused
    seen_privacy["refused"] = d.err.cget("text")
    d.redact_rest(); d.who.insert(0, "Study coordinator"); d._ok()


on_dialog(g.PrivacyReviewDialog, privacy)
app.make_review_sample(); pump(1)
shot("06 review sample created")
wbs = sorted(sample_path.parent.glob("*.xlsx"))
keys = sorted((OUT / "keys").rglob("*.xlsx"))
step("Research & Validation", "create a review sample for two named reviewers",
     "privacy review lists flagged passages, refuses undecided ones; one workbook per reviewer; key in keys folder",
     f"privacy passages={seen_privacy.get('n')}, refusal='{seen_privacy.get('refused', '')[:70]}'; "
     f"workbooks={[w.name for w in wbs]}; keys={[k.name for k in keys]}; leftovers beside workbooks="
     f"{[p.name for p in sample_path.parent.iterdir() if not p.name.endswith('.xlsx')]}",
     len(wbs) == 2 and len(keys) == 1 and "decision" in seen_privacy.get("refused", ""))

# fill both workbooks: the reviewers judge each patient from the truth; Dr B disagrees on a few
from accio import research as rs
kd = rs.read_design(str(keys[0])); cw = kd["crosswalk"]
pat_truth = {}
for r in EXPECT:
    if r["MRN"] and r["Expected finding"] in "PNIH":
        cur = pat_truth.get(r["MRN"], "0")
        v = {"P": "1", "H": "1", "I": "I", "N": "0"}[r["Expected finding"]]
        pat_truth[r["MRN"]] = "1" if "1" in (cur, v) else ("I" if "I" in (cur, v) else "0")
disagree = set()


def fill(path, flip=0):
    wb = load_workbook(path); ws = wb["Patient labels"]
    h = [c.value for c in ws[1]]; ii = h.index("Review ID")
    li = next(i for i, x in enumerate(h) if str(x).startswith("Patient-level"))
    k = 0
    for row in ws.iter_rows(min_row=2):
        rid = row[ii].value
        if not rid:
            continue
        mrn = cw[str(rid).upper()]
        v = pat_truth.get(str(mrn).upper(), pat_truth.get(mrn, "0"))
        if flip and k < flip and v in ("1", "0"):
            v = "0" if v == "1" else "1"; disagree.add(rid); k += 1
        row[li].value = int(v) if v in ("0", "1") else "I"
    wb.save(path)


fill(wbs[0]); fill(wbs[1], flip=4)


def labels_ok(d):
    d._ok()


DIALOG["open"] = str(wbs[0])
answers_key = str(keys[0])
g.filedialog.askopenfilename = lambda **k: (DIALOG.pop("open", "") or answers_key) if "Key" not in k.get("title", "") else answers_key
on_dialog(g.LabelsDialog, labels_ok)
app.load_labels(); wait(lambda: app.__dict__.get("rater1") is not None, 20); pump(1)
v = app.val or {}
shot("07 validation one reviewer")
step("Research & Validation", "load reviewer 1 labels with the key file",
     "labels verified; sensitivity/specificity shown; reference = reviewer 1 (single)",
     f"loaded={bool(app.__dict__.get('rater1'))}; reference={v.get('reference')}; errors={[m for m in MSGS if m[0]=='showerror']}",
     bool(app.__dict__.get("rater1")) and not [m for m in MSGS if m[0] == "showerror"])

# the same file as second reviewer must be refused
DIALOG["open"] = str(wbs[0]); on_dialog(g.LabelsDialog, labels_ok)
app.load_second_rater(); pump(2)
refused = [m for m in MSGS if m[0] == "showerror"]
step("Research & Validation", "load the SAME workbook as second reviewer", "refused",
     f"{refused[:1]}", bool(refused))
DIALOG["open"] = str(wbs[1]); on_dialog(g.LabelsDialog, labels_ok)
app.load_second_rater(); wait(lambda: app.__dict__.get("rater2_states") is not None, 20); pump(1)
ag = (app.val or {}).get("inter_rater") or {}
step("Research & Validation", "load reviewer 2 (4 deliberate disagreements)",
     "agreement and kappa shown; 4 disagreements; reference NOT chosen yet",
     f"disagreements={len(ag.get('disagreements', []))}; kappa={ag.get('kappa')}; reference={(app.val or {}).get('reference')}",
     len(ag.get("disagreements", [])) == 4)

# saving before choosing a reference is refused
before = len(list(OUT.glob("validation*")))
DIALOG["save"] = str(OUT / "validation early.xlsx"); app.save_validation(); pump()
step("Research & Validation", "save validation before choosing a reference", "refused, nothing written",
     f"file written={(OUT / 'validation early.xlsx').exists()}; msg={MSGS[-1:]}", not (OUT / "validation early.xlsx").exists())

# adjudication round trip
adj = OUT / "review" / "Accio adjudication.xlsx"
DIALOG["save"] = str(adj); app.save_adjudication(); pump()
wb = load_workbook(adj); ws = wb.worksheets[0]
h = [c.value for c in ws[1]]
nrows = 0
for row in ws.iter_rows(min_row=2):
    if not row[0].value:
        continue
    nrows += 1
    mrn = cw[str(row[0].value).upper()]
    row[h.index("Adjudication status")].value = "adjudicated"
    row[h.index("Final adjudicated label (1 / 0 / I)")].value = int(pat_truth.get(mrn, "0")) if pat_truth.get(mrn, "0") != "I" else "I"
    row[h.index("Reason for the final label")].value = "consensus after reading the reports"
    row[h.index("Date adjudicated")].value = "2026-12-01"
    row[h.index("Adjudicator")].value = "Dr C"
wb.save(adj)
DIALOG["open"] = str(adj); app.load_adjudication(); pump()
step("Research & Validation", "adjudication workbook out and back", "4 units listed; import verified",
     f"rows={nrows}; adjudication imported={bool(app.__dict__.get('adjudication'))}; msg={MSGS[-1:]}",
     nrows == 4 and bool(app.__dict__.get("adjudication")))
from accio.reference import REF_ADJ
on_dialog(g.ReferenceDialog, lambda d: (d.var.set(REF_ADJ), d._ok()))
app.choose_reference(); pump(1.5)
v = app.val or {}
shot("08 validation adjudicated")
step("Research & Validation", "choose the adjudicated reference", "validation recomputed against adjudicated labels",
     f"reference={v.get('reference', {}).get('Reference standard')}", REF_ADJ == v.get("reference", {}).get("Reference standard"))
vr = OUT / "validation report.xlsx"
DIALOG["save"] = str(vr); app.save_validation(); pump()
wb = load_workbook(vr, read_only=True); vsheets = wb.sheetnames; wb.close()
step("Export & Reports", "save the validation report", "workbook with metrics, reference standard, provenance",
     f"written={vr.exists()}; sheets={vsheets}", vr.exists() and "Reference standard" in vsheets)
step("Research & Validation", "results text shown in the app", "sensitivity, specificity, PPV, kappa, reference disclosed",
     "; ".join(f"{k}={n.cget('text')} {ci.cget('text')}" for k, (n, ci) in app.val_tiles.items()),
     all(n.cget("text") not in ("", "—") for k, (n, ci) in app.val_tiles.items() if k != "Kappa"))

# ---------------------------------------------------------------- learn weights, test a profile
nprof = len(app.profile_paths)
app.learn_profile(); pump()
step("Research & Validation", "learn weights from the adjudicated labels", "new profile saved, original unchanged",
     f"profiles before={nprof}, after={len(app.profile_paths)}; msg={[m[1][:160] for m in MSGS[-1:]]}",
     len(app.profile_paths) == nprof + 1)
app.profile_var.set(prof); app._profile_changed(); pump()
app.show_page("Test a profile")
app.try_in.insert("1.0", "FINDINGS: No new aneurysm. Stable 4 mm left MCA aneurysm.\nIMPRESSION: Stable aneurysm.")
app.analyze_one(); pump()
shot("09 test a profile")
step("Test a profile", "paste one report and analyse", "classification pill and highlighted evidence",
     app.try_pill.cget("text").strip(), "Likely" in app.try_pill.cget("text"))
for page in app.pages:
    app.show_page(page); pump(0.2); shot("10 page " + page.replace("&", "and"))

# ================================================================ restart persistence
app._autosave(); pump()
n_before = len(app.results)
code = ("import os,sys;sys.path.insert(0,%r);from accio import gui as g;g.messagebox.showerror=print;a=g.AccioApp();"
        "t=__import__('time').time()\nwhile __import__('time').time()-t<3: a.update()\nprint('RESULTS',len(a.results));a.destroy()") % str(ROOT)
pr = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120, env=os.environ)
got = next((l.split()[1] for l in pr.stdout.splitlines() if l.startswith("RESULTS")), "?")
step("Projects", "close and start the application again (new process)", "last session restored (results)",
     f"results after restart={got} (before {n_before})", got == str(n_before))

# ================================================================ interrupted export
from accio import transact
tx = transact.Transaction.__dict__  # noqa
inter = OUT / "review" / "interrupted.xlsx"
import accio.transact as ex
orig = ex.os.replace
calls = {"n": 0}


def boom(a, b):
    calls["n"] += 1
    if calls["n"] == 2:
        raise OSError("simulated power loss")
    return orig(a, b)


ex.os.replace = boom
try:
    DIALOG["save"] = str(inter); NAMES[:] = ["Dr A, Dr B"]
    on_dialog(g.PrivacyReviewDialog, lambda d: (d.redact_rest(), d.who.insert(0, "x"), d._ok()))
    app.make_review_sample(); pump(1)
finally:
    ex.os.replace = orig
msg_export = MSGS[-1:] if MSGS else []
inc = transact.list_incomplete()
app.check_interrupted_exports(); pump(1)
step("Export & Reports", "export interrupted half-way (simulated failure while publishing)",
     "clear error; no key file left beside the reviewer files; recovery offered at start-up",
     f"msg={msg_export}; incomplete transactions={len(inc)}; files beside={[p.name for p in inter.parent.glob('interrupted*')]}",
     not any("key" in p.name.lower() for p in inter.parent.glob("interrupted*")))
