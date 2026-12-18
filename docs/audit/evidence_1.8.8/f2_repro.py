"""F2 evidence: one reviewer's filled workbook is loaded as BOTH reviewer 1 and reviewer 2 through the GUI
handlers. Usage (Python with tkinter): python f2_repro.py <accio source root>. Synthetic data only."""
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
from test_agreement_187 import _fill, _read  # noqa: E402
from test_integrity_186 import _app, _gui, cohort, export  # noqa: E402

mp = MonkeyPatch()
res = cohort()
_s, _d, w, k = export(tmp, res, ["a1", "b1", "c1", "e1", "n1"], "R.xlsx")
codes = sorted(read_design(k)["crosswalk"])
f = _fill(w, tmp / "reviewer1.xlsx", {c.upper(): v for c, v in zip(codes, ["P", "N", "I", "P", "N"])})
msgs = []
app = _app(mp, res, msgs)
g = _gui()
mp.setattr(g.filedialog, "askopenfilename", lambda **kw: str(k))
for handler in (app._labels_loaded, app._rater2_loaded):
    s, i = _read(f)
    if hasattr(g, "_file_sha"):
        i["sha256"] = g._file_sha(f)       # 1.8.8 dialog supplies the file hash
    handler(s["labels"], REVIEW_ID, 0, DESIGN_ACCIO, i["Design ID"], workbook=i, states=s)
print("Accio", accio.__version__, "tree:", root.name)
ag = app.val.get("inter_rater")
if ag:
    print("Second reviewer ACCEPTED: units", ag["units"], "| 3-category kappa", ag.get("3-category kappa"),
          "| disagreements", len(ag["disagreements"]))
else:
    print("Second reviewer REFUSED:", [m[1].split("\n\n")[-1] for m in msgs if m[0] == "showerror"])
mp.undo()
