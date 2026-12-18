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

    def demo_workflow():
        """1.9: the bundled synthetic demo project, end to end without a window: spreadsheet + CSV + folder of
        documents (txt, docx, rtf, pdf and deliberately broken files) -> analysis -> Excel results -> project
        file saved and reopened. Checks the counts a user would see against the demo's expected results."""
        import csv
        from accio.engine import Profile, analyze_many
        from accio.export import export
        from accio.ingest import guess_mapping, preview_rows, split_header
        from accio.pipeline import guard_incomplete, prepare_reports, run_summary
        from accio.project import load_project, save_project
        base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
        demo = next((d for d in (base / "demo" / "Accio demo project", base / "demo") if
                     (d / "expected_results.csv").exists()), None)
        if demo is None:
            raise FileNotFoundError(f"demo project not bundled under {base / 'demo'}")
        prof = Profile.load(base / "profiles" / "Intracranial aneurysm (example).json")
        truth = {r["Accession"]: r for r in csv.DictReader(open(demo / "expected_results.csv", encoding="utf-8"))
                 if r["Accession"]}
        want = {"P": ("Likely",), "N": ("Unlikely",), "I": ("Possible",), "H": ("Likely", "Possible")}
        seen, wrong, total = 0, [], 0
        for name in ("reports_main.xlsx", "reports_extra.csv", "report_files"):
            src = demo / name
            if src.is_dir():
                prep = prepare_reports(str(src), False, patient_folders=True)
            else:
                header, data = split_header(preview_rows(str(src)), 1)
                m = guess_mapping(header, data)
                prep = prepare_reports(str(src), True, m)
            res, _ = guard_incomplete(analyze_many(prep.reports, prof), prep.problems)
            if src.is_dir() and len(prep.problems) != 4:
                raise AssertionError(f"expected 4 unreadable demo files, got {len(prep.problems)}")
            for r in res:
                acc = r.meta.get("Accession") or next((a for a in truth if a in (r.source or "")), "")
                t = truth.get(acc)
                if t and t["Expected finding"] in want:
                    seen += 1
                    if r.classification not in want[t["Expected finding"]]:
                        wrong.append(acc)
            total += len(res)
            out = tmp / "demo" / (name + " results.xlsx")
            out.parent.mkdir(parents=True, exist_ok=True)
            export(res, prof, str(out), run_info=prep.info, problems=prep.problems, flow=prep.flow)
            proj = tmp / "demo" / (name + ".accio")
            save_project(proj, res, prof, {"run_summary": run_summary(res, prep.flow, prep.problems)})
            back = load_project(proj)
            if len(back["results"]) != len(res) or not out.exists():
                raise AssertionError(f"{name}: project or Excel results did not round-trip")
        if wrong or seen < 400:
            raise AssertionError(f"{len(wrong)} of {seen} demo reports classified unexpectedly: {wrong[:5]}")
        return f"{total} demo reports analysed, {seen} checked against expected results, exported, reopened"
    check("demo project end to end (import, analysis, export, project)", demo_workflow)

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
