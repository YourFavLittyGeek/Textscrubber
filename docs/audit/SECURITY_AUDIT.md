# Security and privacy audit

## Data handled
Radiology reports with MRNs, accession numbers and dates are protected health information. MRNs stay in
every export by user decision (v1.3); exports must be stored under the institution's research data rules.

## Where data goes
| Path | Content | Status |
|---|---|---|
| Input files | read only | Never modified |
| Output .xlsx | MRN, report text (optional: "Include highlighted report text"), evidence | User-chosen location |
| `%LOCALAPPDATA%\Accio\last_session.accio` | full results incl. text + MRN (gzip JSON) | **v1.4: moved from Documents** (OneDrive-synced on many PCs); switch "Remember last session"; turning it off deletes the file (S1) |
| `Documents\Accio\settings.json` | theme, profile path, column mapping, AI host/model | No PHI |
| `Documents\Accio\profiles` | keyword profiles | No PHI |
| Network | **None.** Accio opens no network connections (the AI reader that used localhost was removed in v1.4) | — |
| Logging | `traceback.print_exc()` to stderr (invisible under `pythonw`) | Tracebacks may contain file paths, not report text |
| Telemetry, analytics, crash reporting | None | — |
| Clipboard | Only on an explicit Ctrl+C (MRNs) or "Copy paragraph" (methods text) | — |

## Injection and malicious input
* **Excel formula injection**: values starting with `=` are forced to text (test `test_formula_injection_blocked`). openpyxl does not evaluate formulas, so `+`, `-` and `@` cannot execute either.
* **Illegal XML characters**: sanitised (B09). Before this, a crafted report could stop every export.
* **ReDoS**: no exponential patterns; adversarial inputs are linear (see TEXT_PROCESSING_AUDIT).
* **Zip bombs and huge files**: DOCX reads one zip member fully into memory. A hostile 1 GB `document.xml` would exhaust memory. This is low risk for a single-user desktop tool reading institutional exports, and is documented.
* **PDF**: pypdf parses untrusted PDFs. Keep the bundled wheel up to date (7.4.0 is bundled).
* **Project files** (`.accio`): gzip JSON loaded with `json.load` into dataclasses. There is no pickle and no code execution. A malformed file raises a caught error.
* **No HTML rendering anywhere**: Tk text widgets display plain text.

## AI reader (removed in v1.4)
The notes below describe the AI reader as audited before it was removed, kept as history.
* Off by default; Ollama must be installed by the user.
* Localhost only, no proxy, no redirects.
* "yes" requires a verbatim quote found in the report (B19). Accio's own classification is never changed.

## Dependencies (bundled wheels, pure Python)
openpyxl 3.1.5, et_xmlfile 2.0.0, pypdf 7.4.0, customtkinter 6.0.0, darkdetect 0.8.0, packaging 26.4,
typing_extensions 4.16.0. No native code, no network at runtime. There is no automated CVE scan in CI yet
(roadmap #15: `pip-audit` step).

## Residual risks
1. Exports and project files are not encrypted. Rely on BitLocker and institutional storage.
2. Unsigned executable. Signing is prepared in CI but needs your certificate.
3. A user can point the AI host at a local proxy that forwards elsewhere. That is outside Accio's control and documented.
