# Test report

> **Historical document.** Written for an earlier version (see the title); its findings are kept as they were. For the current state see `docs/audit/AUDIT_REBUILD_1.8.md` and `docs/audit/SECOND_PASS_1.8.1.md`.

## 1. Automated suite
`python -m unittest discover -s tests` was executed on 2026-12-14:

| Interpreter | Tests | Passed | Failed | Skipped |
|---|---|---|---|---|
| CPython 3.12.3 (Linux) | 55 | 55 | 0 | 0 |
| CPython 3.13.18 (Linux) | 55 | 55 | 0 | 0 |

Baseline before the audit: 23 tests, all passing. They did not catch any of the 22 defects listed in the bug register.

| File | Tests | Covers |
|---|---|---|
| `tests/test_engine.py` | 22 | Matching, acronyms, negation/pseudo-negation, hedging, family history, sections, classification, fuzzy, temporal change, project round-trip, learned weights |
| `tests/test_regressions_v14.py` | 33 | One or more per bug ID in the register, **property test** (400 random Unicode strings: original preserved, offsets exact, deterministic), emoji/RTL/CJK, export integrity (control chars, truncation marker, formula injection), ingest (UTF-16, cp1252, RTF, multiline CSV, duplicate headers), research (patient counting, ID normalisation, inter-rater, date sorting), blinding, sampling-weight correction (worked example) |

During the work one test failed: `test_B12_rtf_body_kept`, because the test string itself was built
wrongly. The string was rebuilt, and the RTF parser was unchanged.

## 2. Benchmarks (executed, see PERFORMANCE_REPORT)
`bench.py` (engine, v1.3 against v1.4), `exp_bench.py` (export), and a GUI timing script (20k-row table).

## 3. GUI smoke tests (executed under Xvfb, Python 3.12)
| Check | Result |
|---|---|
| App starts, profile loads, results fill the table | ✅ |
| Ctrl+C copies the selected MRNs (`['1004507', '1004517']`) | ✅ |
| Sort toggles (`16,9,0,0` → `0,0,9,16`) | ✅ |
| Ctrl+3 switches to Validate | ✅ |
| Report window opens and shows highlights (screenshot) | ✅ |
| Autosave written to `LOCALAPPDATA\Accio`; switching it off deletes the file | ✅ |
| Validate page in light theme, analyze page in dark theme (screenshots) | ✅ |
| CLI on a spreadsheet and on a folder | ✅ (4 and 3 reports) |

## 4. Not executed (needs Windows or a real model)
* Windows 11: installer (`Install_Accio.bat`, `installer.iss`), shortcuts, taskbar icon, `pythonw` start, high-DPI scaling. The CI workflow builds on `windows-latest` when you trigger it.
* A real hospital export at scale (synthetic and sample data only).
* Clipboard on Windows (Tk's clipboard was tested on X11).
