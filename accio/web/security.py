"""Security of the local web server.

Localhost binding alone is not treated as enough: any web page the user visits can send requests to 127.0.0.1,
and other local users or programs can connect to the port. So every request must also pass:

  Host check      the Host header must be 127.0.0.1:<port> or localhost:<port> (defeats DNS rebinding).
  Origin check    when a browser sends Origin (all cross-site requests, all POSTs) it must be this server.
  Session         the API needs a session cookie. A session is created only by presenting the one-time launch
                  token that the launcher passes to the browser it opens (in the URL fragment, which browsers do
                  not send to servers or put in Referer). The cookie is HttpOnly and SameSite=Strict.
  CSRF            every state-changing request must carry the session's CSRF token in X-CSRF-Token (kept in
                  page memory only, never in browser storage).
  Size limits     request bodies are limited (JSON 2 MB, uploads per request see MAX_UPLOAD_BYTES).
  Headers         a strict Content-Security-Policy (self only; no external scripts, fonts or connections),
                  no framing, no referrer, no caching of API responses.
"""
from __future__ import annotations

import hmac
import secrets
import threading
import time

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

SESSION_COOKIE = "accio_session"
CSRF_HEADER = "x-csrf-token"
MAX_JSON_BYTES = 2 * 1024 * 1024
MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024          # one upload request (many files)
SESSION_TTL = 12 * 3600
PUBLIC_API = {"/api/health", "/api/session"}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; "
       "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


class Sessions:
    def __init__(self):
        self.launch_tokens = {}          # token -> expiry
        self.sessions = {}               # session id -> {"csrf", "expires"}
        self.lock = threading.Lock()

    def new_launch_token(self, ttl=300) -> str:
        t = secrets.token_urlsafe(32)
        with self.lock:
            self.launch_tokens[t] = time.time() + ttl
        return t

    def exchange(self, token: str):
        """One-time launch token -> (session id, csrf token), or None."""
        now = time.time()
        with self.lock:
            ok = None
            for t, exp in list(self.launch_tokens.items()):
                if exp < now:
                    del self.launch_tokens[t]
                elif hmac.compare_digest(t.encode(), str(token or "").encode()):
                    ok = t
            if ok is None:
                return None
            del self.launch_tokens[ok]
            sid, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            self.sessions[sid] = {"csrf": csrf, "expires": now + SESSION_TTL}
            return sid, csrf

    def get(self, sid):
        if not sid:
            return None
        with self.lock:
            s = self.sessions.get(sid)
            if s and s["expires"] < time.time():
                del self.sessions[sid]
                s = None
            return s

    def end(self, sid):
        with self.lock:
            self.sessions.pop(sid, None)


def _deny(status, code, msg):
    return JSONResponse({"code": code, "message": msg}, status_code=status, headers={"Cache-Control": "no-store"})


class Guard(BaseHTTPMiddleware):
    def __init__(self, app, sessions: Sessions, port_ref):
        super().__init__(app)
        self.sessions, self.port_ref = sessions, port_ref

    def allowed_hosts(self):
        p = self.port_ref()
        return {f"127.0.0.1:{p}", f"localhost:{p}"}

    async def dispatch(self, request, call_next):
        hosts = self.allowed_hosts()
        if request.headers.get("host", "") not in hosts:
            return _deny(421, "host", "Request refused (wrong Host).")
        origin = request.headers.get("origin")
        if origin is not None and origin.replace("http://", "", 1) not in hosts:
            return _deny(403, "origin", "Request refused (cross-site).")
        path = request.url.path
        if path.startswith("/api/"):
            if request.method not in SAFE_METHODS:
                if origin is None and request.headers.get("sec-fetch-site", "same-origin") not in (
                        "same-origin", "none"):
                    return _deny(403, "origin", "Request refused (cross-site).")
            n = request.headers.get("content-length")
            limit = MAX_UPLOAD_BYTES if path == "/api/uploads" else MAX_JSON_BYTES
            if n is not None:
                try:
                    if int(n) > limit:
                        return _deny(413, "too_large", "The request is too large.")
                except ValueError:
                    return _deny(400, "bad_request", "Bad Content-Length.")
            elif request.method not in SAFE_METHODS:
                return _deny(411, "length_required", "Content-Length is required.")
            if path not in PUBLIC_API:
                s = self.sessions.get(request.cookies.get(SESSION_COOKIE))
                if s is None:
                    return _deny(401, "session", "Not signed in to this Accio Web session. Open Accio Web from "
                                                 "its launcher window.")
                if request.method not in SAFE_METHODS and not hmac.compare_digest(
                        s["csrf"].encode(), request.headers.get(CSRF_HEADER, "").encode()):
                    return _deny(403, "csrf", "Request refused (missing or wrong CSRF token).")
                request.state.session = s
        resp = await call_next(request)
        resp.headers["Content-Security-Policy"] = CSP
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        resp.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        if path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp
