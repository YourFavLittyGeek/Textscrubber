"""Uploaded files: validated, stored under the web app's private uploads folder, grouped into inputs.

  * only known extensions are accepted, and the first bytes must match the type (zip for .xlsx/.docx, %PDF ...);
  * names are reduced to a safe file name; relative folder paths (folder uploads) are cleaned: no absolute paths,
    drive letters, '..', or control characters - a file can never be written outside its upload folder;
  * per-file and per-upload size limits; the number of files is limited;
  * every upload gets a random ID; nothing about the patient is in a path or URL.
"""
from __future__ import annotations

import re
import secrets
import shutil
import time
from pathlib import Path, PurePosixPath

from .storage import uploads_dir

TABLE_EXT = {".xlsx", ".xlsm", ".csv"}           # the same types the engine reads
DOC_EXT = {".txt", ".rtf", ".docx", ".pdf", ".text"}
PROJECT_EXT = {".accio"}
ALL_EXT = TABLE_EXT | DOC_EXT | PROJECT_EXT
MAX_FILE_BYTES = 512 * 1024 * 1024
MAX_FILES = 20000
MAX_DEPTH = 8
MAGIC = {".xlsx": (b"PK\x03\x04",), ".xlsm": (b"PK\x03\x04",), ".docx": (b"PK\x03\x04",), ".pdf": (b"%PDF",),
         ".accio": (b"\x1f\x8b",)}
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class UploadError(ValueError):
    pass


def safe_part(name: str) -> str:
    n = _BAD.sub("_", str(name)).strip().strip(".")
    n = n[:120]
    if not n or n.upper().split(".")[0] in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                                            *(f"LPT{i}" for i in range(1, 10))}:
        n = f"file_{secrets.token_hex(3)}"
    return n


def safe_relpath(rel: str) -> PurePosixPath:
    """A client-supplied relative path, made safe to join under an upload folder."""
    rel = str(rel or "").replace("\\", "/")
    if re.match(r"^[A-Za-z]:", rel) or rel.startswith("/"):
        raise UploadError("Absolute paths are not accepted.")
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise UploadError("Paths with '..' are not accepted.")
    if not parts:
        raise UploadError("Empty file name.")
    if len(parts) > MAX_DEPTH:
        raise UploadError("Folder nesting is too deep.")
    return PurePosixPath(*[safe_part(p) for p in parts])


def check_magic(ext: str, head: bytes):
    want = MAGIC.get(ext)
    if want and not any(head.startswith(m) for m in want):
        raise UploadError(f"A {ext} file did not look like a {ext} file.")
    if ext in {".csv", ".tsv", ".txt", ".text", ".rtf"} and b"\x00" in head[:4096] and not (
            head.startswith(b"\xff\xfe") or head.startswith(b"\xfe\xff")):
        raise UploadError(f"A {ext} file contained binary data.")


class Upload:
    def __init__(self, uid: str, root: Path):
        self.id, self.root = uid, root
        self.files = []          # relative PurePosixPath
        self.skipped = []        # unsupported files inside folders (listed as Unsupported, content not kept)

    def inputs(self):
        """Group files into inputs: each top-level folder is one folder input; each spreadsheet given directly is
        one table input; loose documents together form one folder input; .accio files are projects."""
        groups, out = {}, []
        for rel in self.files + [PurePosixPath(x) for x in self.skipped]:
            ext = rel.suffix.lower()
            if len(rel.parts) > 1:
                groups.setdefault(rel.parts[0], []).append(rel)
            elif ext in TABLE_EXT:
                out.append({"input_id": f"t:{rel}", "kind": "table", "label": rel.name, "files": 1})
            elif ext in PROJECT_EXT:
                out.append({"input_id": f"p:{rel}", "kind": "project", "label": rel.name, "files": 1})
            else:
                groups.setdefault("", []).append(rel)
        for top, rels in groups.items():
            out.append({"input_id": f"f:{top}", "kind": "folder", "label": top or "Documents",
                        "files": len(rels),
                        "tables_inside": sum(1 for r in rels if r.suffix.lower() in TABLE_EXT)})
        return out

    def path_of(self, input_id: str) -> Path:
        kind, _, name = input_id.partition(":")
        if kind in ("t", "p"):
            p = self.root / safe_relpath(name)
            if p.parent != self.root or not p.is_file():
                raise UploadError("Unknown input.")
            return p
        if kind == "f":
            if not name:                            # loose documents were stored in their own folder
                return self.root / "_documents"
            p = self.root / safe_part(name)
            if p.parent != self.root or not p.is_dir():
                raise UploadError("Unknown input.")
            return p
        raise UploadError("Unknown input.")


class Uploads:
    def __init__(self):
        self.items = {}

    def create(self) -> Upload:
        uid = secrets.token_hex(12)
        root = uploads_dir() / uid
        root.mkdir(parents=True)
        u = Upload(uid, root)
        self.items[uid] = u
        return u

    def get(self, uid) -> Upload:
        u = self.items.get(str(uid))
        if u is None:
            raise UploadError("Unknown upload (uploads are kept only while Accio Web is running).")
        return u

    async def add_file(self, u: Upload, upload_file, relpath: str):
        if len(u.files) >= MAX_FILES:
            raise UploadError("Too many files in one upload.")
        rel = safe_relpath(relpath or upload_file.filename or "")
        ext = rel.suffix.lower()
        if ext not in ALL_EXT:
            if len(rel.parts) == 1:
                raise UploadError(f"Files of type {ext or '(none)'} are not accepted.")
            # Inside a report folder: like the desktop app, the file is listed as "Unsupported" in the extraction
            # report. Only an empty placeholder with its name is stored; its content is never read or kept.
            dest = u.root / rel
            if u.root not in dest.parents:
                raise UploadError("Invalid path.")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.touch()
            u.skipped.append(str(rel))
            return 0
        if len(rel.parts) == 1 and ext in DOC_EXT:
            rel = PurePosixPath("_documents") / rel
            # a loose document; inputs() groups it into the "Documents" folder input
        dest = (u.root / rel)
        if u.root not in dest.parents:
            raise UploadError("Invalid path.")
        dest.parent.mkdir(parents=True, exist_ok=True)
        size, head = 0, b""
        tmp = dest.with_name(dest.name + ".part")
        with open(tmp, "wb") as fh:
            while True:
                chunk = await upload_file.read(1024 * 1024)
                if not chunk:
                    break
                if not head:
                    head = chunk[:8192]
                size += len(chunk)
                if size > MAX_FILE_BYTES:
                    fh.close()
                    tmp.unlink(missing_ok=True)
                    raise UploadError("A file is larger than the 512 MB limit.")
                fh.write(chunk)
        try:
            check_magic(ext, head)
        except UploadError:
            tmp.unlink(missing_ok=True)
            raise
        if dest.exists():
            tmp.unlink(missing_ok=True)
            raise UploadError("Two files with the same name and folder in one upload.")
        tmp.replace(dest)
        u.files.append(rel if rel.parts[0] != "_documents" else PurePosixPath(rel.name))
        return size

    def cleanup(self, max_age_hours=24):
        """Remove upload folders of earlier runs (they may hold patient data)."""
        cutoff = time.time() - max_age_hours * 3600
        for d in uploads_dir().iterdir():
            if d.is_dir() and d.name not in self.items and d.stat().st_mtime < cutoff:
                shutil.rmtree(d, ignore_errors=True)
