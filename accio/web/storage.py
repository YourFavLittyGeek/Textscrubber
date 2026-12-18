"""Local storage of the web app: folders under Accio's protected per-user area, and a small SQLite database for
application state (known projects, background jobs). Projects themselves stay .accio files (project.py)."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path

from ..transact import data_root


def web_root() -> Path:
    d = data_root() / "web"
    d.mkdir(parents=True, exist_ok=True)
    return d


def sub(name) -> Path:
    d = web_root() / name
    d.mkdir(parents=True, exist_ok=True)
    return d


def projects_dir() -> Path:
    return sub("projects")


def uploads_dir() -> Path:
    return sub("uploads")


def outputs_dir() -> Path:
    return sub("outputs")


SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, name TEXT NOT NULL, file TEXT NOT NULL,
    created REAL NOT NULL, opened REAL NOT NULL);
CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, kind TEXT NOT NULL, status TEXT NOT NULL, created REAL NOT NULL,
    updated REAL NOT NULL, done INTEGER DEFAULT 0, total INTEGER DEFAULT 0, message TEXT DEFAULT '',
    project_id TEXT DEFAULT '');
"""


class State:
    """Thread-safe access to the SQLite state database (one connection per call; WAL mode)."""

    def __init__(self, path=None):
        self.path = Path(path or web_root() / "state.sqlite")
        self.lock = threading.Lock()
        with self._conn() as c:
            c.executescript(SCHEMA)
            c.execute("PRAGMA journal_mode=WAL")

    def _conn(self):
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    def q(self, sql, args=()):
        with self.lock, self._conn() as c:
            return [dict(r) for r in c.execute(sql, args).fetchall()]

    def x(self, sql, args=()):
        with self.lock, self._conn() as c:
            c.execute(sql, args)

    def mark_interrupted(self) -> int:
        """Jobs that were running when the server stopped are recorded as interrupted (never resumed silently)."""
        with self.lock, self._conn() as c:
            cur = c.execute("UPDATE jobs SET status='interrupted', message='The application stopped before this "
                            "job finished; nothing from it was kept. Run it again.', updated=? WHERE status IN "
                            "('queued','running')", (time.time(),))
            return cur.rowcount


SETTINGS_DEFAULTS = {"reviewer": "", "dups": "Mark", "policy": "exclude_confirmed", "followup": True,
                     "stable_pct": 10.0, "deid": False, "review_deid": True, "pseudo": False, "include_text": False}


def load_web_settings() -> dict:
    try:
        d = json.loads((web_root() / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    return {**SETTINGS_DEFAULTS, **{k: v for k, v in d.items() if k in SETTINGS_DEFAULTS}}


def save_web_settings(new: dict) -> dict:
    cur = load_web_settings()
    for k, v in new.items():
        if k not in SETTINGS_DEFAULTS:
            continue
        t = type(SETTINGS_DEFAULTS[k])
        if t is float:
            v = float(v)
            if not 0 <= v <= 100:
                raise ValueError("The stable margin must be from 0 to 100.")
        elif t is bool:
            v = bool(v)
        else:
            v = str(v)[:200]
        cur[k] = v
    if cur["dups"] not in ("Mark", "Remove", "Keep"):
        raise ValueError("Duplicate handling must be Mark, Remove or Keep.")
    from ..eligibility import POLICIES
    if cur["policy"] not in POLICIES:
        raise ValueError("Unknown duplicate policy.")
    tmp = web_root() / "settings.json.tmp"
    tmp.write_text(json.dumps(cur, indent=2), encoding="utf-8")
    os.replace(tmp, web_root() / "settings.json")
    return cur
