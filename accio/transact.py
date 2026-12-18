"""Transactional publishing of files that must appear together (1.8.8, finding F5).

Every export gets a transaction folder in an Accio-controlled area (not the destination folder, so an interrupted
export never leaves report text or MRNs beside the files given to a reviewer). The folder holds the newly written
files, the user's previous files (moved aside, never deleted) and journal.json. The journal holds no patient
identifiers: only the transaction id, times, destination paths, file roles, SHA-256 hashes, states and errors.

States, in order: prepared -> generated -> validated -> originals-preserved -> published-<role>... -> verified ->
done. A crash at any point leaves the journal; Accio lists unfinished transactions at start-up (list_incomplete)
and the user chooses what to do (recover). Nothing recoverable is ever deleted without that choice.
"""
from __future__ import annotations

import errno
import hashlib
import json
import os
import secrets
import shutil
import time
from pathlib import Path

DONE = "done"
STATES = ("prepared", "generated", "validated", "originals-preserved", "published", "verified", DONE)
KEY_SUFFIX = " - Accio key (do not share).xlsx"
CLOUD_MARKERS = ("onedrive", "dropbox", "google drive", "googledrive", "my drive", "icloud drive", "iclouddrive",
                 "box", "box sync", "pcloud", "nextcloud", "owncloud", "sharepoint")


# ---- where things live ----------------------------------------------------------------------------------------
def data_root() -> Path:
    """Accio's protected per-user area: %LOCALAPPDATA%\\Accio on Windows (not synced by OneDrive), else
    ~/.local/share/Accio. ACCIO_DATA_DIR overrides it (used by tests)."""
    if os.environ.get("ACCIO_DATA_DIR"):
        return Path(os.environ["ACCIO_DATA_DIR"])
    if os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "Accio"
    return Path.home() / ".local" / "share" / "Accio"


def _private_dir(p: Path) -> Path:
    p.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(p, 0o700)
    except OSError:
        pass
    return p


def transactions_dir() -> Path:
    return _private_dir(data_root() / "transactions")


def previous_dir() -> Path:
    """Where files replaced by an authorised overwrite are kept after a successful export."""
    return _private_dir(data_root() / "previous exports")


def default_keys_dir() -> Path:
    """Documents/Accio/keys (Q3); ACCIO_KEYS_DIR overrides it."""
    if os.environ.get("ACCIO_KEYS_DIR"):
        return Path(os.environ["ACCIO_KEYS_DIR"])
    return Path.home() / "Documents" / "Accio" / "keys"


def key_location_warnings(key_path, workbook_path=None) -> list:
    """Plain-language reasons a key-file location is risky. Empty list = no concern detected (not a guarantee)."""
    kp = Path(key_path).resolve() if key_path else None
    out = []
    if kp is None:
        return out
    if workbook_path and kp.parent == Path(workbook_path).resolve().parent:
        out.append("The key file would be saved in the SAME folder as the reviewer workbook. Anyone given that "
                   "folder would also get the link from review codes to patients.")
    parts = [x.lower() for x in kp.parts]
    hit = next((x for x in parts for m in CLOUD_MARKERS if x == m or x.startswith(m + " ") or x.startswith(m + "-")),
               None)
    if hit:
        out.append(f"The folder looks cloud-synchronised or shared (“{hit}”). The key file contains MRNs; keep it "
                   "on a local, access-controlled drive.")
    if str(kp).startswith("\\\\"):
        out.append("The folder is on a network share. Make sure only you (and authorised staff) can open it.")
    return out


# ---- small helpers ----------------------------------------------------------------------------------------------
def sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _move(src: Path, dst: Path):
    """os.replace, or copy + verify + remove across volumes. Never removes the source unless the copy matches."""
    try:
        os.replace(src, dst)
        return
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
    shutil.copy2(src, dst)
    if sha256(src) != sha256(dst):
        os.remove(dst)
        raise OSError(errno.EIO, f"copy of {src.name} did not verify")
    os.remove(src)


def _fsync_write(path: Path, data: bytes):
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        try:
            os.fsync(f.fileno())
        except OSError:
            pass
    os.replace(tmp, path)


class Transaction:
    """One export. Files are identified by role (e.g. "workbook", "key")."""

    def __init__(self, kind: str, destinations: dict):
        self.txid = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(4)
        self.dir = _private_dir(transactions_dir() / self.txid)
        self.journal = {"txid": self.txid, "kind": kind, "started": time.strftime("%Y-%m-%d %H:%M:%S"),
                        "app": _app_version(), "state": "prepared",
                        "destinations": {r: str(Path(p)) for r, p in destinations.items()},
                        "new_sha256": {}, "previous": {}, "published": [], "history": [], "errors": []}
        self.set_state("prepared")

    # journal ------------------------------------------------------------------------------------------------
    def save(self):
        _fsync_write(self.dir / "journal.json", json.dumps(self.journal, indent=1).encode("utf-8"))

    def set_state(self, state: str, **extra):
        self.journal["state"] = state
        self.journal.update(extra)
        self.journal["history"].append([time.strftime("%Y-%m-%d %H:%M:%S"), state])
        self.save()

    def new_path(self, role: str) -> Path:
        return self.dir / f"new-{role}.xlsx"

    def prev_path(self, role: str) -> Path:
        return self.dir / f"previous-{role}.xlsx"

    def part_path(self, role: str) -> Path:
        d = Path(self.journal["destinations"][role])
        return d.with_name(f"~accio-{self.txid}-{role}.part")

    # steps ------------------------------------------------------------------------------------------------------
    def generated(self):
        self.set_state("generated", new_sha256={r: sha256(self.new_path(r)) for r in self.journal["destinations"]})

    def preserve_originals(self, overwrite: bool):
        for role, dest in self.journal["destinations"].items():
            dest = Path(dest)
            if dest.exists():
                if not overwrite:
                    raise FileExistsError(dest.name)
                h = sha256(dest)
                _move(dest, self.prev_path(role))
                self.journal["previous"][role] = h
                self.save()
        self.set_state("originals-preserved")

    def publish(self):
        for role, dest in self.journal["destinations"].items():
            dest, part = Path(dest), self.part_path(role)
            if dest.exists():
                raise FileExistsError(dest.name)
            shutil.copyfile(self.new_path(role), part)
            os.replace(part, dest)
            self.journal["published"].append(role)
            self.set_state(f"published-{role}")

    def rollback(self) -> list:
        """Undo a failed export. Returns a list of problems (empty = everything back as before). Removes a
        destination only if it is byte-for-byte the file this transaction wrote."""
        problems = []
        for role, dest in self.journal["destinations"].items():
            dest, part = Path(dest), self.part_path(role)
            try:
                if part.exists():
                    os.remove(part)
                if dest.exists() and self.journal["new_sha256"].get(role) == sha256(dest):
                    os.remove(dest)
                if self.prev_path(role).exists():
                    if dest.exists():
                        problems.append(f"“{dest.name}” was changed by someone else; your previous version was "
                                        "kept in the recovery folder")
                    else:
                        _move(self.prev_path(role), dest)
            except OSError as e:
                problems.append(f"“{dest.name}”: {type(e).__name__}: {e}")
        self.set_state("rolled-back" if not problems else "rollback-failed", errors=self.journal["errors"] + problems)
        return problems

    def finish(self) -> dict:
        """After verification: move any previous files to 'previous exports', delete the transaction folder.
        Returns {"previous_dir": path or None, "cleanup_error": text or None}. A cleanup failure is reported,
        never ignored."""
        self.set_state("verified")
        kept = None
        try:
            prevs = [self.prev_path(r) for r in self.journal["destinations"] if self.prev_path(r).exists()]
            if prevs:
                kept = _private_dir(previous_dir() / self.txid)
                for p in prevs:
                    role = p.stem.split("previous-", 1)[1]
                    _move(p, kept / Path(self.journal["destinations"][role]).name)
            self.set_state(DONE)
            shutil.rmtree(self.dir)
            return {"previous_dir": str(kept) if kept else None, "cleanup_error": None}
        except OSError as e:
            return {"previous_dir": str(kept) if kept else None,
                    "cleanup_error": f"Accio could not delete its temporary folder “{self.dir}” ({type(e).__name__}: "
                                     f"{e}). It may contain a copy of the key file (MRNs). Delete it when the file is "
                                     "no longer locked."}

    def discard(self) -> str | None:
        """Delete the transaction folder after a clean rollback. Returns an error text instead of ignoring one."""
        try:
            shutil.rmtree(self.dir)
            return None
        except OSError as e:
            return (f"Accio could not delete its temporary folder “{self.dir}” ({type(e).__name__}: {e}); it may "
                    "contain report text or MRNs. Delete it manually.")


def _app_version():
    try:
        from . import __version__
        return __version__
    except Exception:  # noqa: BLE001
        return "?"


# ---- start-up recovery ------------------------------------------------------------------------------------------
def list_incomplete() -> list:
    """Unfinished transactions (crash, power loss, failed rollback). Each entry is a report dict:
    txid, kind, started, state, transaction folder, destinations with what is on disk, user action required."""
    out = []
    base = data_root() / "transactions"
    if not base.is_dir():
        return out
    for d in sorted(base.iterdir()):
        j = d / "journal.json"
        if not d.is_dir():
            continue
        try:
            journal = json.loads(j.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            journal = {"txid": d.name, "kind": "?", "started": "?", "state": "unreadable journal",
                       "destinations": {}, "new_sha256": {}, "previous": {}}
        if journal.get("state") == DONE and not any(d.iterdir()):
            continue
        out.append(describe(journal, d))
    return out


def describe(journal: dict, d: Path) -> dict:
    files = {}
    for role, dest in journal.get("destinations", {}).items():
        p = Path(dest)
        state = "absent"
        if p.exists():
            state = ("new file from this export" if journal.get("new_sha256", {}).get(role) == sha256(p)
                     else "other file (not written by this export)")
        files[role] = {"destination": dest, "on_disk": state,
                       "previous_version_kept": (d / f"previous-{role}.xlsx").exists(),
                       "part_file": p.with_name(f"~accio-{journal.get('txid')}-{role}.part").exists()}
    all_new = bool(files) and all(f["on_disk"] == "new file from this export" for f in files.values())
    return {"txid": journal.get("txid", d.name), "kind": journal.get("kind"), "started": journal.get("started"),
            "state": journal.get("state"), "recovery_dir": str(d), "files": files, "all_new_published": all_new,
            "sensitive": "The recovery folder may contain report text and a key file with MRNs.",
            "action": "Choose: restore the previous files, keep the new files (only if both were published and "
                      "check out as a pair), or decide later. Nothing is deleted until you choose."}


def recover(txid: str, action: str, verify=None) -> dict:
    """action "restore": remove what this export published (only files byte-identical to it), put any previous
    versions back, delete stray .part files, then delete the transaction folder.
    action "keep": allowed only when every new file is published unchanged and verify(destinations) passes;
    previous versions move to 'previous exports'.
    Returns {"ok": bool, "problems": [...], "previous_dir": ...}."""
    d = data_root() / "transactions" / txid
    journal = json.loads((d / "journal.json").read_text(encoding="utf-8"))
    tx = Transaction.__new__(Transaction)
    tx.txid, tx.dir, tx.journal = txid, d, journal
    journal.setdefault("history", [])
    journal.setdefault("errors", [])
    if action == "restore":
        problems = tx.rollback()
        if not problems:
            err = tx.discard()
            if err:
                problems.append(err)
        return {"ok": not problems, "problems": problems, "previous_dir": None}
    if action == "keep":
        info = describe(journal, d)
        if not info["all_new_published"]:
            return {"ok": False, "problems": ["Not every new file is in place unchanged; restore instead."],
                    "previous_dir": None}
        if verify is not None:
            try:
                verify(journal["destinations"])
            except Exception as e:  # noqa: BLE001
                return {"ok": False, "problems": [f"The published files do not check out as a pair: {e}"],
                        "previous_dir": None}
        for role in journal["destinations"]:
            part = tx.part_path(role)
            if part.exists():
                os.remove(part)
        res = tx.finish()
        return {"ok": not res["cleanup_error"], "problems": [res["cleanup_error"]] if res["cleanup_error"] else [],
                "previous_dir": res["previous_dir"]}
    raise ValueError(action)

