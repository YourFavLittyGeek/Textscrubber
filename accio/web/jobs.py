"""Background jobs (analysis): one thread each, progress and cancellation, recorded in SQLite so a job that was
running when the application stopped is shown as interrupted afterwards (never silently resumed)."""
from __future__ import annotations

import logging
import secrets
import threading
import time
import traceback

from .. import services

log = logging.getLogger("accio.web")


def safe_trace(e) -> str:
    """Where an unexpected error happened, without its message (messages can contain data)."""
    tb = traceback.extract_tb(e.__traceback__)
    where = "; ".join(f"{f.filename.rsplit('/', 1)[-1].rsplit(chr(92), 1)[-1]}:{f.lineno}" for f in tb[-4:])
    return f"{type(e).__name__} at {where}"


class Jobs:
    def __init__(self, state):
        self.state = state
        self.live = {}           # id -> {"cancel": Event, "thread", "result", "stage"}
        self.lock = threading.Lock()

    def start(self, kind, project_id, fn):
        """fn(progress(i, n), stage(text), cancelled() -> bool) -> result dict. Only one job runs at a time."""
        with self.lock:
            if any(j["thread"].is_alive() for j in self.live.values()):
                raise services.RefusedError("Another analysis is still running; wait for it or cancel it.")
            jid = secrets.token_hex(8)
            ev = threading.Event()
            now = time.time()
            self.state.x("INSERT INTO jobs (id, kind, status, created, updated, project_id) VALUES (?,?,?,?,?,?)",
                         (jid, kind, "running", now, now, project_id or ""))
            rec = {"cancel": ev, "result": None, "stage": "Starting…"}

            def progress(i, n):
                if i % 25 == 0 or i == n:
                    self.state.x("UPDATE jobs SET done=?, total=?, updated=? WHERE id=?", (i, n, time.time(), jid))

            def stage(t):
                rec["stage"] = str(t)

            def run():
                try:
                    rec["result"] = fn(progress, stage, ev.is_set)
                    self._finish(jid, "done", "Finished.")
                except services.CancelledError as e:
                    self._finish(jid, "cancelled", str(e))
                except services.ServiceError as e:
                    rec["error_code"] = e.code
                    self._finish(jid, "failed", str(e))
                except Exception as e:     # noqa: BLE001 - never leak the message: it can contain data
                    ref = secrets.token_hex(4)
                    log.error("job %s failed (%s): %s", jid, ref, safe_trace(e))
                    self._finish(jid, "failed", f"Unexpected error while running the job (reference {ref}). "
                                                "Nothing was saved from it.")
            t = threading.Thread(target=run, name=f"accio-job-{jid}", daemon=True)
            rec["thread"] = t
            self.live[jid] = rec
            t.start()
            return jid

    def _finish(self, jid, status, msg):
        self.state.x("UPDATE jobs SET status=?, message=?, updated=? WHERE id=?", (status, msg, time.time(), jid))

    def get(self, jid):
        rows = self.state.q("SELECT * FROM jobs WHERE id=?", (str(jid),))
        if not rows:
            return None
        j = rows[0]
        live = self.live.get(j["id"])
        j["stage"] = live["stage"] if live else ""
        j["result"] = live["result"] if live and j["status"] == "done" else None
        return j

    def cancel(self, jid):
        live = self.live.get(str(jid))
        if live is None or not live["thread"].is_alive():
            return False
        live["cancel"].set()
        return True

    def recent(self, n=20):
        return self.state.q("SELECT id, kind, status, created, updated, done, total, message FROM jobs "
                            "ORDER BY created DESC LIMIT ?", (n,))

    def shutdown(self, timeout=10):
        for live in self.live.values():
            live["cancel"].set()
        for live in self.live.values():
            live["thread"].join(timeout)
