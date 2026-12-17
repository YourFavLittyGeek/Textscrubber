# End-to-end GUI smoke test (real Tk window; run under Xvfb). Synthetic data only.
# Usage: DISPLAY=:9 python3.12 gui_smoke_187.py REPO_PATH OUT_DIR
import sys, time, shutil, types
from pathlib import Path
REPO, OUT = sys.argv[1], Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, REPO); sys.path.insert(0, REPO + "/tests")
_pt = types.ModuleType("pytest"); _pt.mark = types.SimpleNamespace(parametrize=lambda *a, **k: (lambda f: f)); sys.modules.setdefault("pytest", _pt)
from accio import gui
from openpyxl import load_workbook
log = open(OUT / "gui_smoke_187_output.txt", "w")
def P(*a): log.write(" ".join(map(str, a)) + "\n"); log.flush()
asked = []
for n in ("showerror", "showinfo", "showwarning"):
    setattr(gui.messagebox, n, lambda *a, n=n, **k: P(n, str(a[1])[:160].replace("\n", " ")))
gui.messagebox.askyesno = lambda *a, **k: asked.append(a[1]) or True
import test_patch_182 as t
app = gui.AccioApp(); gui.modal = lambda *a, **k: None; gui.open_path = lambda p: None
app.results = t.big(); app.run_info = {"Duplicate policy (research analyses)": "exclude_confirmed"}
gui.filedialog.asksaveasfilename = lambda **k: str(OUT / "rev.xlsx")
app.make_review_sample()
P("privacy review asked first:", "Privacy review" in asked[0], "| files:", sorted(p.name for p in OUT.glob("rev*")))
def reviewer(name, fn, src="rev.xlsx"):
    dst = OUT / name; shutil.copy(OUT / src, dst)
    wb = load_workbook(dst); ws = wb["Patient labels"]; h = [c.value for c in ws[1]]
    li = [i for i, x in enumerate(h) if str(x).startswith("Patient-level")][0]
    for i, row in enumerate(ws.iter_rows(min_row=2)): row[li].value = fn(i)
    wb.save(dst); return dst
r1 = reviewer("r1.xlsx", lambda i: "I" if i == 0 else (None if i == 1 else i % 2))
r2 = reviewer("r2.xlsx", lambda i: 1 if i == 0 else (i % 2 if i % 5 else 1 - i % 2))
key = OUT / "rev - Accio key (do not share).xlsx"
gui.filedialog.askopenfilename = lambda **k: str(key)
for b in ("val_save_btn", "rater2_btn", "learn_btn", "adjud_btn"):
    setattr(app, b, type("B", (object,), {"configure": lambda *a, **k: None})())
app._show_validation = lambda: None; app._autosave = lambda: None
ld = gui.LabelsDialog(app, str(r1), app._labels_loaded)
for _ in range(8): app.update(); time.sleep(0.03)
P("reviewer 1 dialog:", ld.info.cget("text"))
ld._ok()
P("label counts:", app.val.get("label counts"))
P("weighted:", app.val["weighted"], "| note:", app.val.get("weighted_note", "")[:150])
ld2 = gui.LabelsDialog(app, str(r2), app._rater2_loaded)
for _ in range(8): app.update(); time.sleep(0.03)
ld2._ok()
ag = app.val["inter_rater"]
P("agreement: units", ag["units"], "| both answered", ag["3-category n"], "| kappa3", round(ag["3-category kappa"][0], 3),
  "| binary n", ag["binary n (both positive or negative)"], "| missing R1", ag["Missing labels (reviewer 1)"],
  "| to adjudicate", len(ag["disagreements"]))
P("GUI summary:", app._ir_text().strip())
gui.filedialog.asksaveasfilename = lambda **k: str(OUT / "adjudication.xlsx")
app.save_adjudication()
rows = list(load_workbook(OUT / "adjudication.xlsx")["Adjudication"].iter_rows(values_only=True))
P("adjudication rows:", len(rows) - 1, "| first:", rows[1][:3], "| statuses:", {r[5] for r in rows[1:]})
gui.filedialog.asksaveasfilename = lambda **k: str(OUT / "validation.xlsx")
app.save_validation()
P("validation sheets:", load_workbook(OUT / "validation.xlsx").sheetnames)
# wrong key for reviewer 2: a second export from the same cohort
gui.filedialog.asksaveasfilename = lambda **k: str(OUT / "other.xlsx"); app.make_review_sample()
before = app.val["inter_rater"]
r3 = reviewer("r3_other_design.xlsx", lambda i: i % 2, src="other.xlsx")
ld3 = gui.LabelsDialog(app, str(r3), app._rater2_loaded)
for _ in range(5): app.update(); time.sleep(0.03)
ld3._ok()
P("reviewer-2 workbook from another design -> comparison unchanged:", app.val["inter_rater"] is before)
app.destroy()
