"""Save / open an Accio project: results, labels and settings in one file (.accio).

Format versions
  1  (1.9 and earlier) gzip JSON: the run details and "results".
  2  (1.10) the same, plus "format_version", "project_id", "project_name", and structured sections: "sources"
     (one record per input), "runs" (processing runs), "corrections" (the manual-correction overlay, see
     corrections.py) and "audit" (an append-only history of what was done, without patient data).

Rules
  * A version-1 project opens unchanged; the new sections start empty (migrate()).
  * Sections this version does not know are kept and written back unchanged (preserved_sections()).
  * A project written by a NEWER format is never overwritten by this version (ProjectFormatError).
  * When a project holds 1.10-only data (corrections, audit, several sources), its results are stored under
    "results_v2" and "results" is left empty, so Accio 1.9 cannot open it and therefore cannot save over it and
    drop those sections. A project without such data stays readable by 1.9.
  * Saving is atomic (temporary file, then replace); the previous file is kept as a backup (backup_dir()).
  * The automated results are written exactly as analysed; corrections never change them.
"""
from __future__ import annotations

import gzip
import json
import shutil
import uuid
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from . import __version__
from .engine import Hit, Result

AUTOSAVE_NAME = "last_session.accio"
FORMAT_VERSION = 2
SECTIONS = ("sources", "runs", "corrections", "audit")
# keys the application itself manages; everything else in a project file is preserved as found
MANAGED = {"accio_version", "saved", "profile", "results", "results_v2", "format_version", "last_output", "input",
           "mapping", "run_info", "run_summary", "patient_folders", "project_path"}
BACKUPS_KEPT = 5


class ProjectFormatError(OSError):
    """The project cannot be written or read by this version (it was made by a newer one)."""


def file_format_version(path) -> int:
    """The format version of an existing project file (1 when it has none); 0 when it cannot be read."""
    try:
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            head = fh.read(4096)
    except OSError:
        return 0
    i = head.find('"format_version":')
    if i < 0:
        return 1
    try:
        return int(head[i + 17:].lstrip().split(",", 1)[0].split("}", 1)[0])
    except ValueError:
        return 0


def backup_dir():
    from .transact import data_root
    return data_root() / "backups"


def _backup(path):
    """Copy the file about to be replaced into the backups folder (the last BACKUPS_KEPT per project name)."""
    p = Path(path)
    if not p.exists():
        return None
    d = backup_dir()
    try:
        d.mkdir(parents=True, exist_ok=True)
        dst = d / f"{p.stem} {datetime.now():%Y%m%d-%H%M%S-%f}.accio"
        shutil.copy2(p, dst)
        old = sorted(d.glob(f"{p.stem} ????????-*.accio"))
        for x in old[:-BACKUPS_KEPT]:
            x.unlink(missing_ok=True)
        return dst
    except OSError:
        return None          # a failed backup never blocks saving; the atomic replace still protects the file


def list_backups(stem):
    d = backup_dir()
    return sorted(d.glob(f"{stem} ????????-*.accio"), reverse=True) if d.exists() else []


def has_v2_data(extra) -> bool:
    e = extra or {}
    return bool(e.get("corrections") or e.get("audit") or len(e.get("sources") or []) > 1)


def save_project(path, results, profile, extra: dict | None = None, backup=True):
    existing = file_format_version(path) if Path(path).exists() else 0
    if existing > FORMAT_VERSION:
        raise ProjectFormatError(f"{Path(path).name} was saved by a newer version of Accio (project format "
                                 f"{existing}); this version will not overwrite it. Save under another name.")
    extra = dict(extra or {})
    extra.setdefault("project_id", uuid.uuid4().hex)
    head = {
        "accio_version": __version__, "saved": f"{datetime.now():%Y-%m-%d %H:%M:%S}",
        "format_version": FORMAT_VERSION,
        "profile": profile.to_dict() if profile else None,
        **extra,
    }
    head["format_version"] = FORMAT_VERSION
    head.pop("results", None)
    head.pop("results_v2", None)
    key = "results_v2" if has_v2_data(extra) else "results"
    if key == "results_v2":
        head["results"] = []              # Accio 1.9 sees an empty project and never saves over it
    tmp = Path(str(path) + ".tmp")
    # Streamed one result at a time so large runs never build the whole JSON in memory.
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        fh.write(json.dumps(head, ensure_ascii=False)[:-1])
        fh.write(f', "{key}": [')
        for i, r in enumerate(results):
            if i:
                fh.write(",")
            fh.write(json.dumps(asdict(r), ensure_ascii=False))
        fh.write("]}")
    if backup:
        _backup(path)
    tmp.replace(path)          # atomic: a crash never leaves a half-written project
    return path


def migrate(data: dict) -> dict:
    """Bring a loaded project to the current format in memory (nothing is written)."""
    v = int(data.get("format_version") or 1)
    if v > FORMAT_VERSION:
        raise ProjectFormatError(f"This project was saved by a newer version of Accio (project format {v}). "
                                 "Open it with that version.")
    data["format_version_read"] = v
    data["format_version"] = FORMAT_VERSION
    data.setdefault("project_id", uuid.uuid4().hex)
    for k in SECTIONS:
        data.setdefault(k, [])
    return data


def load_project(path):
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        data = json.load(fh)
    rows = data.pop("results_v2", None)
    if rows is None:
        rows = data.get("results", [])
    results = []
    for d in rows:
        hits = [Hit(**h) for h in d.pop("hits", [])]
        results.append(Result(hits=hits, **d))
    data["results"] = results
    return migrate(data)


def preserved_sections(data: dict) -> dict:
    """Everything in a loaded project that the desktop window does not manage itself (project identity, sources,
    runs, corrections, audit and any section from a newer version): written back unchanged on save."""
    return {k: v for k, v in data.items() if k not in MANAGED and k != "format_version_read"}
