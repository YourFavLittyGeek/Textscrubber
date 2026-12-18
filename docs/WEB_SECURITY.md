# Accio Web: security boundaries

Accio Web is a local program. It is designed to be used by one person on their own computer. It is **not** a
server for a network, and it makes no claim of HIPAA compliance, certification or guaranteed de-identification.

## What it protects against

| Threat | Protection |
|---|---|
| Other computers on the network | The server listens on 127.0.0.1 only (loopback); the self-test checks that it cannot be reached on the computer's other addresses. |
| Web pages open in the same browser (cross-site requests, DNS rebinding) | The `Host` header must be `127.0.0.1:<port>` or `localhost:<port>` (else 421). A request with a foreign `Origin` is refused (403). Changes need the `X-CSRF-Token` header, which other sites cannot read or set. The session cookie is `HttpOnly`, `SameSite=Strict`, host-only. |
| Other local users or programs guessing the session | Sign-in needs a one-time launch token (random, 5-minute lifetime, usable once) passed in the URL fragment, which is never sent to a server or kept in history after sign-in (the page removes it). Sessions expire after 12 hours or when Accio Web stops. |
| Clickjacking, injected scripts | `Content-Security-Policy` allows only the app's own scripts, styles and images (`default-src 'self'`), `frame-ancestors 'none'`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`. API responses are `Cache-Control: no-store`. |
| Oversized or malicious uploads | Body size: 2 MB for JSON, 2 GB per upload request, 512 MB per file, 20 000 files. Only spreadsheet, document and project types are accepted, and their first bytes must match the type (a renamed `.exe` is refused). Paths are relative, without `..`, drive letters or absolute paths, and at most 8 folders deep. A file of another type inside a report folder is recorded by name only (empty placeholder) and listed as "Unsupported", like the desktop app does. |
| Path traversal to other files | Uploaded inputs are addressed by ID, never by a path from the browser. Downloads are by random artifact ID, limited to Accio's outputs, projects and key folders. The frontend route serves only files inside `accio/web/static`. Profiles are chosen by file name inside the profiles folder. |
| Patient data in places it does not belong | No MRN or report text in URLs (patients are addressed by a keyed hash), in browser storage, in the server log or in error messages (errors give the exception type; the log has the exception type and source line only). Uploads are deleted when Accio Web stops and at the next start. |
| Accidental second instance, killing other programs | A per-user lock allows one Accio Web at a time. The launcher only checks a port by binding to it; it never stops another process. The health check includes an instance ID, so another program on the same port is never mistaken for Accio Web. |

## Outside the boundary (not protected)

* **Malware or another person using your Windows account.** Anything running as you can read your files,
  including Accio's projects, outputs and key files. Use Windows account security and disk encryption.
* **Shared computers.** Another person signed in as you can use an open Accio Web session.
* **Browser extensions** with permission to read all pages can read what Accio Web shows.
* **Files you export.** Excel files and project files you save or download contain the data you chose to include.
  Keep them in protected locations; key files must be kept apart from reviewer workbooks.
* **Rule-based redaction** (optional) finds common identifier patterns. It is not guaranteed de-identification;
  review the output before sharing.

## No external services

Accio Web loads no fonts, scripts or images from the internet, sends no telemetry and calls no cloud or remote
service. The browser end-to-end test records every request the page makes and fails if any goes elsewhere than
the local server.

## Interrupted work

Results are written to a temporary file and renamed into place only when complete. Reviewer packages and other
exports use Accio's transactional export (all files or none). A job that was running when Accio Web stopped is
marked "interrupted" at the next start; incomplete transactions are listed under Settings & Diagnostics with a
restore action.
