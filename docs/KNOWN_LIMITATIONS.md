# Known limitations (1.10.0)

## Verification
* **The Windows installers and executables of 1.10 have not been built or run yet.** They are built and tested by the
  GitHub Actions workflow (frozen self-tests, silent install, installed self-test, silent uninstall for both
  programs), which runs only when the branch is pushed. The push has not been authorised yet. The web program was
  packaged and its frozen self-test run on Linux only (see the 1.10 test report).
* Not tested on a clean Windows machine outside CI, with a corporate proxy, antivirus, or a locked-down browser.
* The browser end-to-end test runs in Chromium. Edge (Chromium) is expected to behave the same; Firefox and Safari were
  not tested.

## Accio Web
* One user, one computer: no accounts, no sharing between users, no network access by design.
* One analysis job runs at a time.
* Uploads are copied into Accio's private folder (inputs are not read in place). Very large inputs therefore need
  the same free space again while Accio Web runs.
* There is no profile editor or term-suggestion tool in the browser; use the desktop app. Profiles are shared
  through the same folder.
* Running extra profiles in the same analysis ("also run") is available in the desktop app only.
* When a session expires (12 hours) or Accio Web is restarted, use **Open in browser** in the Accio Web window to sign
  in again. An old browser tab cannot sign itself in.
* Measured performance (synthetic data, 30 000 reports): an analysis takes about 100 s and uses about 0.6 GB of
  memory; table pages about 0.3 s. Much larger cohorts are not tested.

## Desktop app
* Manual corrections, multi-input runs and on-screen timelines are in Accio Web only. The desktop keeps corrections
  that are in a project, but does not show them.

## Methods (unchanged, as in 1.9)
* Lesion matching across time uses the reported location. Series without a location, or with an uncertain match,
  are flagged, not resolved.
* Increased / Decreased / Stable use a fixed percentage margin on reported numbers. They are not independently
  validated clinical growth criteria.
* Rule-based redaction is not guaranteed de-identification.
* Results are automated output for research review. They are not diagnoses and have not been clinically validated.
