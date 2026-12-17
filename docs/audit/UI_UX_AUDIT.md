# UI/UX audit

> **Historical document.** Written for an earlier version (see the title); its findings are kept as they were. For the current state see `docs/audit/AUDIT_REBUILD_1.8.md` and `docs/audit/SECOND_PASS_1.8.1.md`.

Context: you chose the **Percival** design system (cSS repo) in v1.1: tokens, sidebar, header bar,
cards, light and dark themes. A full visual redesign would overturn that decision, so this audit fixes
**workflow and usability** inside the existing system and lists larger design proposals in the roadmap.

## Screen-by-screen
| Screen | Assessment | v1.4 change |
|---|---|---|
| Sidebar | Clear nav, theme switch, signature | **"Remember last session" switch** (privacy, S1) |
| Analyze, steps 1–3 | Linear, matches the real task; column mapper only for spreadsheets | — |
| Analyze, header | Open/Save project, Open Excel | — |
| Results table | Filter, search, double-click | **Enter** opens a report; **Ctrl+C** copies selected MRNs (to pull charts); **sort toggles** (B23); hint line lists shortcuts |
| Report window | Highlighted text + evidence | Highlights now land correctly on text with invisible characters (B03) |
| Single report | Paste and analyse, Ctrl+Enter | — |
| Validate | Review sample → labels → statistics | Reviewer file no longer contains Accio's answers (B26); labels dialog reports **conflicting labels** (B24) |
| Methods | Auto-generated paragraph, copy | — |
| Profile editor | Concepts, synonyms, thresholds, typo switch | — |

## Keyboard shortcuts (new)
Ctrl+O open reports · Ctrl+R / F5 run · Ctrl+S save project · Ctrl+F search · Ctrl+1…4 pages ·
Enter open report · Ctrl+C copy MRNs · Ctrl+Enter analyse (Single report).

## Not applicable or not done
* Browser compatibility, responsive web layout: desktop Tk app (minimum size 1120×720 enforced).
* Drag-and-drop of files: Tk has no native file drop without the `tkdnd` binary, which cannot be bundled offline without native code. Recommended later.
* Undo/redo: Accio never edits the reports. Profile edits are saved as files, and "Copy" duplicates a profile before you experiment.

## Verified
Screenshots under Xvfb: the analyze page (dark), the report window and the validate page (light) render with no
clipped controls. The GUI smoke test drove the clipboard, sort toggle, Ctrl+3, opening a report, the
and the autosave switch (TEST_REPORT §3).
