"""F9 evidence: learn a profile from synthetic labels, then validate it on the SAME patients.
Usage (Python with tkinter): python f9_repro.py <accio root>."""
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
from accio.engine import Profile, analyze  # noqa: E402
from accio.research import learn_weights  # noqa: E402
from test_integrity_186 import _app  # noqa: E402

BASE = Profile.from_dict({"name": "Test", "likely_threshold": 2, "possible_threshold": 1,
                          "concepts": [{"name": "aneurysm", "weight": 2, "terms": ["aneurysm"]},
                                       {"name": "sac", "weight": 1, "terms": ["saccular"]}]})


def _cohort(prefix, n=24):
    out = []
    for i in range(n):
        pos = i % 2 == 0
        text = ("Saccular aneurysm of the left MCA, 6 mm." if pos else "No aneurysm. Normal vessels.") \
            if i % 5 else ("Possible aneurysm." if pos else "Saccular outpouching? No aneurysm.")
        out.append(analyze(text, BASE, report_id=f"{prefix}{i}", source=f"{prefix}{i}",
                           meta={"MRN": f"{prefix}{i:05d}", "Report date": "2025-01-01"}))
    return out


def _labels(results):
    return {r.meta["MRN"]: (i % 2 == 0) for i, r in enumerate(results)}



train = _cohort("TR")
d, _s = learn_weights(train, _labels(train), "MRN", BASE)
prof = Profile.from_dict(d)
print("Accio", accio.__version__, "tree:", root.name, "| provenance recorded in the profile:",
      bool(getattr(prof, "provenance", None)))
mp = MonkeyPatch()
msgs = []
app = _app(mp, train, msgs)
app.current_profile = lambda: prof
app._labels_loaded(_labels(train), "MRN", 0)
errs = [m[1].split("\n\n")[1] for m in msgs if m[0] == "showerror"]
print("Validation on the 24 training patients:", ("REFUSED: " + errs[0]) if errs else
      f"ACCEPTED (sensitivity {app.val['strict']['Sensitivity'][0]:.2f}, in-sample)")
mp.undo()
