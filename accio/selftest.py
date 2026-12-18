"""Built-in self-test (1.8.8, finding F12): `Accio.exe --self-test <result.json>` checks, without opening a
window, that the installed program can import its modules (GUI toolkit included), find its bundled profiles,
classify a synthetic report, redact synthetic text, and write and re-check a reviewer workbook and key through
the transactional export. Synthetic data only; everything is written to a temporary folder and removed.
Exit code 0 = all checks passed. The windowed build has no console, so the result is written to a file."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import traceback
from pathlib import Path


def run_checks() -> dict:
    checks = {}

    def check(name, fn):
        try:
            out = fn()
            checks[name] = {"ok": True, "detail": out if isinstance(out, (str, int, float)) else ""}
        except Exception as e:  # noqa: BLE001 - every failure is reported, none stops the others
            checks[name] = {"ok": False, "detail": f"{type(e).__name__}: {e}",
                            "trace": traceback.format_exc(limit=4)}

    tmp = Path(tempfile.mkdtemp(prefix="accio-selftest-"))
    os.environ["ACCIO_DATA_DIR"] = str(tmp / "appdata")         # never touches the user's real data area
    os.environ["ACCIO_KEYS_DIR"] = str(tmp / "keys")

    def imports():
        import importlib
        for m in ("accio.gui", "accio.reference", "accio.transact", "accio.selftest"):
            importlib.import_module(m)             # tkinter, customtkinter and every module the GUI uses
        from accio import __version__
        return __version__
    check("imports (including the GUI toolkit)", imports)

    def profiles():
        base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
        found = sorted((base / "profiles").glob("*.json"))
        if not found:
            raise FileNotFoundError(f"no bundled profiles in {base / 'profiles'}")
        from accio.engine import Profile
        for f in found:
            Profile.load(f)
        return len(found)
    check("bundled profiles load", profiles)

    def classify():
        from accio.engine import Profile, analyze
        p = Profile.from_dict({"name": "self-test", "likely_threshold": 2, "possible_threshold": 1,
                               "concepts": [{"name": "aneurysm", "weight": 3, "terms": ["aneurysm"]}]})
        pos = analyze("Saccular aneurysm of the left MCA, 6 mm.", p)
        neg = analyze("No aneurysm. Normal study.", p)
        if pos.classification != "Likely" or neg.classification != "Unlikely":
            raise AssertionError(f"unexpected classes {pos.classification}/{neg.classification}")
        return "Likely / Unlikely as expected"
    check("classification of synthetic reports", classify)

    def redact():
        from accio.deid import deidentify
        t = deidentify("Patient name: Test Person. MRN 4521. Matrix 512 512.", keep_dates=True)[0]
        if "4521" in t or "Person" in t or "512 512" not in t:
            raise AssertionError(t)
        return "identifiers removed, clinical numbers kept"
    check("rule-based redaction", redact)

    def export_pair():
        from accio.engine import Result
        from accio.export import export_review, review_privacy_items
        from accio.research import read_design, read_review_workbook, review_sample, sampling_design, \
            translate_verified
        from accio.transact import list_incomplete
        res = [Result(report_id=f"s{i}", source=f"s{i}", text="Synthetic report.", score=float(i % 3),
                      classification=["Unlikely", "Possible", "Likely"][i % 3], requirement_met=True, found={},
                      hits=[], meta={"MRN": f"ST{i:04d}", "Report date": "2025-01-01"}) for i in range(9)]
        per = {"Likely": 2, "Possible": 2, "Unlikely": 2}
        s = review_sample(res, per, seed=1, unit="patient")
        d = sampling_design(res, s, per, 1, "patient")
        items = review_privacy_items(s, res, d["Policy"], "patient")
        pr = {"decisions": {i["key"]: {"action": "redact"} for i in items}, "acknowledged_by": "self-test"}
        w, k = export_review(s, tmp / "out" / "review.xlsx", d, res, d["Policy"], privacy_review=pr)
        info = read_review_workbook(w)
        translate_verified({a: True for a in info["ids"]}, read_design(k), info)
        if list_incomplete():
            raise AssertionError("an export transaction was left unfinished")
        return f"{len(info['ids'])} review units, pair verified"
    check("transactional reviewer export", export_pair)

    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
    from accio import __version__
    return {"accio": __version__, "frozen": bool(getattr(sys, "frozen", False)), "python": sys.version.split()[0],
            "executable": sys.executable, "ok": all(c["ok"] for c in checks.values()), "checks": checks}


def main(argv) -> int:
    out = argv[argv.index("--self-test") + 1] if len(argv) > argv.index("--self-test") + 1 else "accio-self-test.json"
    result = run_checks()
    Path(out).write_text(json.dumps(result, indent=2), encoding="utf-8")
    return 0 if result["ok"] else 1
