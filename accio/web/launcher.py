"""Accio Web launcher ("Accio Web.exe").

Starts the local server on 127.0.0.1 (a free port, preferring 8765-8799), waits until /api/health answers with
THIS process's instance ID (so a different program on the port is never mistaken for Accio), then opens the
default browser with a one-time sign-in token in the URL fragment. A small window shows that the server is running
and has "Open in browser" (a fresh one-time token each time) and "Stop". Closing the window stops the server.

Only one Accio Web runs per user (a lock file); a second start says so instead of starting another server.
No other process is ever stopped or killed.

  Accio Web.exe                 normal start (window + browser)
  Accio Web.exe --no-window     server only; prints the sign-in URL; Ctrl+C stops it
  Accio Web.exe --no-browser    do not open the browser
  Accio Web.exe --self-test OUT start, check health / frontend / security, stop; write a JSON report to OUT
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

PORTS = range(8765, 8800)


def free_port() -> int:
    for p in PORTS:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class InstanceLock:
    """One Accio Web per user. The OS releases the lock if the process dies, so a crash never blocks a restart."""

    def __init__(self, path: Path):
        self.path, self.fh = path, None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fh = open(self.path, "a+")
        try:
            if os.name == "nt":
                import msvcrt
                self.fh.seek(0)
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            self.fh.close()
            self.fh = None
            return False

    def release(self):
        if self.fh:
            try:
                if os.name == "nt":
                    import msvcrt
                    self.fh.seek(0)
                    msvcrt.locking(self.fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            self.fh.close()
            self.fh = None


def setup_logging():
    from .storage import web_root
    h = logging.FileHandler(web_root() / "accio-web.log", encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    lg = logging.getLogger("accio.web")
    lg.addHandler(h)
    lg.setLevel(logging.INFO)


class Server:
    def __init__(self, port=None):
        import uvicorn
        from .app import create_app
        self.port = port or free_port()
        self.app = create_app(lambda: self.port)
        cfg = uvicorn.Config(self.app, host="127.0.0.1", port=self.port, log_level="warning", access_log=False,
                             server_header=False, date_header=False, lifespan="off", log_config=None)
        self.server = uvicorn.Server(cfg)
        self.thread = threading.Thread(target=self.server.run, name="accio-web-server", daemon=True)

    @property
    def base(self):
        return f"http://127.0.0.1:{self.port}"

    def start(self, timeout=30) -> bool:
        self.thread.start()
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self.healthy():
                return True
            time.sleep(0.15)
        return False

    def healthy(self) -> bool:
        """True only if the server on the port is THIS process's Accio Web (instance ID matches)."""
        try:
            with urllib.request.urlopen(f"{self.base}/api/health", timeout=2) as r:
                d = json.loads(r.read().decode("utf-8"))
            return d.get("app") == "accio-web" and d.get("instance") == self.app.state.instance
        except Exception:                  # noqa: BLE001
            return False

    def sign_in_url(self) -> str:
        return f"{self.base}/#launch={self.app.state.sessions.new_launch_token()}"

    def stop(self, timeout=15):
        try:
            self.app.state.jobs.shutdown(timeout=5)
        except Exception:                  # noqa: BLE001
            pass
        self.server.should_exit = True
        self.thread.join(timeout)
        try:
            import shutil
            from .storage import uploads_dir
            for d in uploads_dir().iterdir():          # uploaded files may hold patient data
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass


def self_test(out_path) -> int:
    """For the frozen build and CI: start on a free port, check, stop. Exit code 0 = all checks passed."""
    checks, ok = [], True

    def check(name, fn):
        nonlocal ok
        try:
            res = fn()
            checks.append({"check": name, "ok": bool(res), "detail": "" if res is True else str(res)})
            ok &= bool(res)
        except Exception as e:             # noqa: BLE001
            checks.append({"check": name, "ok": False, "detail": f"{type(e).__name__}: {e}"})
            ok = False
    srv = Server()
    check("server starts on 127.0.0.1 and answers its own health check", srv.start)

    def get(path, headers=None):
        req = urllib.request.Request(srv.base + path, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
    import urllib.error
    check("packaged frontend is served", lambda: get("/")[0] == 200 and b"<div id=\"root\">" in get("/")[1])
    check("frontend script asset is served", lambda: _asset_ok(get))
    check("API refuses requests without a session", lambda: get("/api/projects")[0] == 401)
    check("API refuses a foreign Host header", lambda: get("/api/health", {"Host": "evil.example"})[0] == 421)
    check("server is not reachable on other interfaces", lambda: _not_external(srv.port))

    def signed_in():
        import http.cookiejar
        jar = http.cookiejar.CookieJar()
        op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        tok = srv.app.state.sessions.new_launch_token()
        req = urllib.request.Request(srv.base + "/api/session", data=json.dumps({"token": tok}).encode(),
                                     headers={"Content-Type": "application/json", "Origin": srv.base})
        csrf = json.loads(op.open(req, timeout=5).read())["csrf"]
        st = json.loads(op.open(srv.base + "/api/session/state", timeout=5).read())
        req = urllib.request.Request(srv.base + "/api/profile-test", data=json.dumps(
            {"profile": "Intracranial aneurysm (example).json", "text": "Saccular aneurysm of the left MCA, 6 mm."}
        ).encode(), headers={"Content-Type": "application/json", "X-CSRF-Token": csrf, "Origin": srv.base})
        res = json.loads(op.open(req, timeout=10).read())
        return st["csrf"] == csrf and res["classification"] in ("Likely", "Possible")
    check("sign-in with a one-time token, then a profile test through the API", signed_in)
    srv.stop()
    check("server stops cleanly", lambda: not srv.thread.is_alive())
    from .. import __version__
    rep = {"accio_version": __version__, "frozen": bool(getattr(sys, "frozen", False)), "ok": ok, "checks": checks}
    Path(out_path).write_text(json.dumps(rep, indent=2), encoding="utf-8")
    return 0 if ok else 1


def _asset_ok(get):
    import re
    html = get("/")[1].decode("utf-8", "replace")
    m = re.search(r'src="(/assets/[^"]+\.js)"', html)
    return bool(m) and get(m.group(1))[0] == 200


def _not_external(port):
    """Connecting through a non-loopback address of this machine must fail (the server binds 127.0.0.1 only)."""
    try:
        addrs = {a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    except OSError:
        addrs = set()
    addrs = {a for a in addrs if not a.startswith("127.")}
    for a in addrs:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(1)
            if s.connect_ex((a, port)) == 0:
                return f"reachable on {a}"
    return True


def run_window(srv: Server, open_browser=True):
    import tkinter as tk
    root = tk.Tk()
    root.title("Accio Web")
    root.geometry("440x210")
    root.resizable(False, False)
    tk.Label(root, text="Accio Web is running", font=("Segoe UI", 14, "bold")).pack(pady=(18, 4))
    tk.Label(root, text=f"{srv.base}  —  on this computer only (127.0.0.1)", font=("Segoe UI", 10)).pack()
    tk.Label(root, text="Keep this window open while you use Accio in the browser.\nClosing it stops Accio Web.",
             font=("Segoe UI", 9), fg="#667085").pack(pady=8)
    fr = tk.Frame(root)
    fr.pack(pady=6)

    def open_b():
        webbrowser.open(srv.sign_in_url())

    def stop():
        root.title("Accio Web — stopping…")
        root.update()
        srv.stop()
        root.destroy()
    tk.Button(fr, text="Open in browser", width=16, command=open_b).pack(side="left", padx=6)
    tk.Button(fr, text="Stop Accio Web", width=16, command=stop).pack(side="left", padx=6)
    root.protocol("WM_DELETE_WINDOW", stop)
    try:
        from ..appdirs import app_dir
        ico = Path(getattr(sys, "_MEIPASS", app_dir())) / "assets" / "accio.ico"
        if os.name == "nt" and ico.exists():
            root.iconbitmap(str(ico))
    except Exception:                      # noqa: BLE001
        pass
    if open_browser:
        root.after(300, open_b)
    root.mainloop()


def _ensure_streams():
    """A windowed (no console) build has no stdout/stderr; give them a sink so nothing fails writing to None."""
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))


def main(argv=None):
    _ensure_streams()
    ap = argparse.ArgumentParser(prog="Accio Web")
    ap.add_argument("--no-window", action="store_true")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--self-test", metavar="OUT")
    ap.add_argument("--port", type=int)
    a = ap.parse_args(argv)
    if a.self_test:
        return self_test(a.self_test)
    from .storage import web_root
    lock = InstanceLock(web_root() / "instance.lock")
    if not lock.acquire():
        msg = ("Accio Web is already running. Use its window (Open in browser), or stop it there before starting "
               "it again.")
        if a.no_window:
            print(msg, file=sys.stderr)
        else:
            try:
                import tkinter as tk
                from tkinter import messagebox
                r = tk.Tk()
                r.withdraw()
                messagebox.showinfo("Accio Web", msg)
                r.destroy()
            except Exception:              # noqa: BLE001
                print(msg, file=sys.stderr)
        return 2
    try:
        setup_logging()
        if a.port and not (1024 <= a.port <= 65535):
            print("Choose a port from 1024 to 65535.", file=sys.stderr)
            return 2
        srv = Server(a.port)
        if not srv.start():
            print("Accio Web could not start its local server.", file=sys.stderr)
            srv.stop()
            return 1
        if a.no_window:
            url = srv.sign_in_url()
            print(f"Accio Web is running on {srv.base} (this computer only).", flush=True)
            print(f"Sign in (one-time link): {url}", flush=True)
            if not a.no_browser:
                webbrowser.open(url)
            try:
                while srv.thread.is_alive():
                    time.sleep(0.5)
            except KeyboardInterrupt:
                pass
            srv.stop()
        else:
            run_window(srv, open_browser=not a.no_browser)
        return 0
    finally:
        lock.release()


if __name__ == "__main__":
    sys.exit(main())
