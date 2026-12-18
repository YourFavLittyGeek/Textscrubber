# Installing Accio 1.10

There are two separate Windows programs. Install either or both; they do not depend on each other.

| Program | Installer | Installs to | Shortcut |
|---|---|---|---|
| Accio (desktop window) | `Accio-Setup-1.10.0.exe` | `%LOCALAPPDATA%\Programs\Accio` | Accio |
| Accio Web (browser interface) | `Accio-Web-Setup-1.10.0.exe` | `%LOCALAPPDATA%\Programs\Accio Web` | Accio Web |

Both installers:

* need no administrator rights (per-user install);
* include Python and all components; Accio Web also includes its prebuilt browser pages, so neither needs Python,
  Node.js or a terminal;
* add Start Menu shortcuts (and a desktop shortcut if you tick it) and an uninstaller;
* are not code-signed yet: Windows may say "Windows protected your PC". Click *More info → Run anyway*.

There is no published release. The installers are built by the GitHub Actions workflow *Build Windows installer*
(artifact *Accio-Windows*) when the development branch is pushed.

## Silent install (IT)

```
Accio-Web-Setup-1.10.0.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CURRENTUSER
"%LOCALAPPDATA%\Programs\Accio Web\unins000.exe" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART
```

The same switches work for `Accio-Setup-1.10.0.exe`.

## Check an installation

```
"%LOCALAPPDATA%\Programs\Accio Web\Accio Web.exe" --self-test result.json
"%LOCALAPPDATA%\Programs\Accio\Accio.exe" --self-test result.json
```

Exit code 0 means every check passed. The details are in `result.json`. The web self-test starts the server on a free
local port, checks the pages, the security checks and a profile test, then stops. It opens no window or browser.

## Starting Accio Web

Open **Accio Web** from the Start Menu. A small window says *Accio Web is running* and your default browser opens
signed in. Keep the window open while you work. **Open in browser** gives a fresh sign-in, and **Stop Accio Web**
(or closing the window) stops the server. Starting it a second time only tells you it is already running.

Other options: `--no-browser`, and `--no-window` (prints a one-time sign-in link and runs until Ctrl+C).

## Uninstalling

Use Start Menu → *Uninstall Accio Web* (or *Uninstall Accio*). Your projects, outputs, profiles and settings in
`Documents\Accio` and `%LOCALAPPDATA%\Accio` are kept.

## Building from source

* Desktop: `Build_Accio_exe.bat`.
* Web: `Build_Accio_Web_exe.bat`. It uses the committed frontend in `accio\web\static`. Rebuild the frontend only
  when you change it: `cd web && npm ci && npm run build`.
* Developers: `pip install -r requirements-dev.txt -c requirements-lock.txt`, then
  `python -m accio.web.launcher` (or `python run_accio_web.py`).
