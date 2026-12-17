# Performance report

> **Historical document.** Written for an earlier version (see the title); its findings are kept as they were. For the current state see `docs/audit/AUDIT_REBUILD_1.8.md` and `docs/audit/SECOND_PASS_1.8.1.md`.

Machine: Linux container (cloud VM), CPython 3.13 for the engine and export, 3.12 + Xvfb for the GUI.
Each figure is a single run, so treat the absolute times as indicative; the ratios are the useful part.
Baseline = commit `caeb777` (v1.3), checked out into a scratch folder and run with the same script
(`bench.py`: a mix of positive, negative and intermediate MRI reports, seed 1).

## Analysis engine
| Workload | v1.3 | v1.4 | Change |
|---|---|---|---|
| 100 reports | 0.03 s (3,885/s) | 0.02 s (5,171/s) | +33 % |
| 2,000 reports | 0.50 s (4,021/s) | 0.37 s (5,351/s) | +33 % |
| 20,000 reports | 4.88 s (4,100/s) | 3.68 s (5,433/s) | **+33 %** |
| One 1.5 MB report (9,000 sentences) | 22.89 s | 1.71 s | **13×** |
| One 1 MB report with 20,000 hits | 9.52 s | 1.2 s | 8× |

What changed:
1. **De-duplication** O(n²) → O(n log n) (B07).
2. **One combined regex per concept**, run once over the whole report, with matches assigned to sentences by bisection. Before, every synonym ran on every sentence: 7.7 M `finditer` calls for 22k reports.
3. **Section lookup** by bisection instead of a linear scan per hit.

A per-sentence pre-filter was tried first and **gave no gain** (the combined `any_re` search cost as much as it saved), so it was removed. The equivalence check showed 0 differences across 8,006 texts.

The remaining cost is the context regexes per hit (about 40 % of analysis time). They are already
windowed, and further work there would trade clarity for little gain.

## Excel export
| Rows | v1.3 | v1.4 |
|---|---|---|
| 1,000 reports | 12.7–13.3 s | **0.7 s** (19×) |
| 4,000 reports | not finished in 200 s (killed) | 2.8 s |

Cause: `ws.max_row` recomputed across all cells after every appended row, which is quadratic (B08).

## GUI (20,000 results, Xvfb)
| Action | Time |
|---|---|
| Fill results table | 0.18 s |
| Search keystroke (filter + redraw) | 0.08 s |
| Column sort | < 0.01 s |

The table is fast enough that virtualisation or debouncing would add complexity without measurable benefit, so neither was added.

## Memory
Results hold each report once (`Result.text`); hits hold offsets plus the sentence. The matching view is
a temporary per report. For 20k typical reports the process stays well under 300 MB (observed; not
profiled with tracemalloc).
