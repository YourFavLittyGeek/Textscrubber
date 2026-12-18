"""F3 evidence: after two reviewers are loaded, what reference does validation use, can it be saved without a
choice, and can an adjudication be imported? Usage (Python with tkinter): python f3_repro.py <accio root>."""
import os
import sys
import tempfile
from pathlib import Path

root = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(root), str(root / "tests")]
tmp = Path(tempfile.mkdtemp())
os.environ.update(ACCIO_DATA_DIR=str(tmp / "appdata"), ACCIO_KEYS_DIR=str(tmp / "keys"))
from _pytest.monkeypatch import MonkeyPatch  # noqa: E402
import accio  # noqa: E402
from accio.research import DESIGN_ACCIO, REVIEW_ID, read_design  # noqa: E402
import accio.export as ex  # noqa: E402
from test_agreement_187 import _fill, _read  # noqa: E402
from test_integrity_186 import _app, _gui, cohort, export  # noqa: E402

mp = MonkeyPatch()
mp.setattr(_gui().simpledialog if hasattr(_gui(), "simpledialog") else _gui(), "askstring",
           lambda *a, **k: "R1", raising=False)
res = cohort()
kw = {"reviewers": ["R1", "R2"]} if "reviewers" in ex.export_review.__code__.co_varnames else {}
_s, _d, w, k = export(tmp, res, ["a1", "b1", "c1", "e1", "n1"], "R.xlsx", **kw)
w2 = ex.reviewer_paths(tmp / "R.xlsx", ["R1", "R2"])[1] if kw else w
codes = sorted(read_design(k)["crosswalk"])
f1 = _fill(w, tmp / "r1.xlsx", {c.upper(): v for c, v in zip(codes, ["P", "N", "I", "P", "N"])})
f2 = _fill(w2, tmp / "r2.xlsx", {c.upper(): v for c, v in zip(codes, ["P", "N", "P", "N", "N"])})
msgs = []
app = _app(mp, res, msgs)
g = _gui()
mp.setattr(g.filedialog, "askopenfilename", lambda **kw: str(k))
for handler, f in ((app._labels_loaded, f1), (app._rater2_loaded, f2)):
    s, i = _read(f)
    handler(s["labels"], REVIEW_ID, 0, DESIGN_ACCIO, i["Design ID"], workbook=i, states=s)
print("Accio", accio.__version__, "tree:", root.name)
print("Labels used for validation after loading 2 reviewers:",
      "reviewer 1's" if app.val["labels"] == len(app.labels1) else "other")
print("Reference standard recorded in the results:", app.val.get("reference", "NONE (not disclosed)"))
print("Adjudication import available:", hasattr(g.AccioApp, "load_adjudication"))
app.current_profile = lambda: type("P", (), {"name": "t"})()
mp.setattr(g.filedialog, "asksaveasfilename", lambda **kw: str(tmp / "v.xlsx"))
msgs.clear()
g.AccioApp.save_validation(app)
print("Save validation report without choosing a reference:",
      "REFUSED" if msgs and msgs[-1][0] == "showerror" else ("saved" if (tmp / "v.xlsx").exists() else msgs))
mp.undo()
