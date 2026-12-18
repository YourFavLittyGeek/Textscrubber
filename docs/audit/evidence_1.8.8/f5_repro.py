"""F5 evidence: kill a review export (hard os._exit) after the files are written. Lists what is left beside the
reviewer's workbook. Usage: python f5_repro.py <accio source root>. Synthetic data only."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(sys.argv[1]).resolve()
tests = Path(__file__).resolve().parents[3] / "tests"
out = Path(tempfile.mkdtemp())
env = dict(os.environ, ACCIO_DATA_DIR=str(out / "appdata"), ACCIO_KEYS_DIR=str(out / "keys"))
child = f"""
import os, sys, openpyxl
sys.path[:0] = [{str(root)!r}, {str(tests)!r}]
from accio.export import export_review
from test_integrity_186 import cohort, design_for
real = openpyxl.Workbook.save
n = [0]
def save(self, p):
    real(self, p); n[0] += 1
    if n[0] == 2: os._exit(70)          # both files written, process killed before publishing
openpyxl.Workbook.save = save
res = cohort(); s, d = design_for(res, ["a1", "b1", "n1"])
export_review(s, {str(out / 'share' / 'rev.xlsx')!r}, d, res, "exclude_confirmed")
"""
(out / "share").mkdir()
p = subprocess.run([sys.executable, "-c", child], env=env, capture_output=True, text=True)
print("exit code:", p.returncode, p.stderr[-300:])
print("Left in the folder given to the reviewer:")
for f in sorted((out / "share").rglob("*")):
    print("  ", f.relative_to(out / "share"))
print("Any file there containing an MRN:")
import openpyxl
hit = []
for f in (out / "share").rglob("*.xlsx"):
    wb = openpyxl.load_workbook(f, read_only=True)
    if any("M111" in str(c) for ws in wb for r in ws.iter_rows(values_only=True) for c in r if c):
        hit.append(str(f.relative_to(out / "share")))
    wb.close()
print("  ", hit or "none")
