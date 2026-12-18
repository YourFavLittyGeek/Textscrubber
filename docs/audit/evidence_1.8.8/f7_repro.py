"""F7 evidence: export a reviewer workbook with the default settings and no privacy decisions.
Usage: python f7_repro.py <accio root>. Synthetic text only."""
import inspect
import os
import sys
import tempfile
from pathlib import Path

root = Path(sys.argv[1]).resolve()
here = Path(__file__).resolve().parents[3] / "tests"
sys.path[:0] = [str(root), str(here)]
tmp = Path(tempfile.mkdtemp())
os.environ.update(ACCIO_DATA_DIR=str(tmp / "appdata"), ACCIO_KEYS_DIR=str(tmp / "keys"))
from openpyxl import load_workbook  # noqa: E402
import accio  # noqa: E402
from accio.export import ReviewExportError, export_review  # noqa: E402
from accio.research import sampling_design  # noqa: E402
from test_privacy_review_187 import POL, _cohort  # noqa: E402

res = _cohort()
by = {r.source: r for r in res}
s = [by["a1"], by["b1"]]
d = sampling_design(res, s, {"Likely": 1, "Unlikely": 1}, 1, "patient", POL)
print("Accio", accio.__version__, "tree:", root.name, "| export_review default deid =",
      inspect.signature(export_review).parameters["deid"].default)
try:
    w, k = export_review(s, tmp / "rev.xlsx", d, res, POL)
    text = " ".join(str(c) for r in load_workbook(w)["Reports"].iter_rows(min_row=2, values_only=True)
                    for c in r if c is not None)
    print("Written WITHOUT any passage-level decision. Identifiers in the reviewer workbook:",
          [x for x in ("Mary Major", "55501", "555 222 3333") if x in text])
except ReviewExportError as e:
    print("REFUSED:", str(e).splitlines()[0])
