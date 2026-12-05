"""Folder sync: keep the documents table in step with a folder or network share.

    aiadaptiv sync ROOT [--every SECONDS] [--dry-run]

Each supported file under ROOT (see `ingest.SUPPORTED_TYPES`) becomes one
document. Its level comes from the policy's `folders:` rules applied to the
file's path relative to ROOT (`Policy.folder_level`): the longest matching
folder wins, and a file no rule covers gets the highest level, so a folder
someone forgot to list is never exposed.

A run compares the files with the documents previously synced from ROOT
(`Document.source_path` under ROOT):

- new file -> added
- same bytes, same level -> unchanged (nothing is re-embedded)
- same bytes, new level (a rule changed, or the file moved between folders
  with a different level) -> level updated on the document and its chunks
- changed bytes -> re-ingested
- file gone -> its document is deleted

Every file runs in its own savepoint, so one unreadable file is reported and
skipped without undoing the rest. Hidden files and folders (".x"), Office lock
files ("~$x") and unsupported types are ignored.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from aiadaptiv import ingest
from aiadaptiv.config import Policy
from aiadaptiv.models import Chunk, Document

log = logging.getLogger(__name__)


@dataclass
class SyncResult:
    added: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    relabelled: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)

    def summary(self) -> str:
        return (
            f"added {len(self.added)}, updated {len(self.updated)}, "
            f"level changed {len(self.relabelled)}, unchanged {len(self.unchanged)}, "
            f"removed {len(self.removed)}, failed {len(self.failed)}"
        )


def scan(root: Path) -> list[tuple[str, Path]]:
    """(path relative to root in POSIX form, absolute path) of every file to
    sync, sorted. Skips hidden entries, Office lock files and unsupported types."""
    root = root.resolve()
    found: list[tuple[str, Path]] = []
    for path in root.rglob("*"):
        rel = path.relative_to(root)
        if any(part.startswith(".") for part in rel.parts):
            continue
        if path.name.startswith("~$") or not path.is_file():
            continue
        if ingest.file_extension(path.name) not in ingest.SUPPORTED_TYPES:
            continue
        found.append((rel.as_posix(), path))
    return sorted(found)


def source_key(root: Path, relative: str) -> str:
    return f"{root.resolve().as_posix().rstrip('/')}/{relative}"


def sync_folder(
    session: Session, root: Path, policy: Policy, *, dry_run: bool = False
) -> SyncResult:
    """Bring the documents synced from `root` in line with its files.

    Flushes but does not commit (the caller owns the transaction). With
    `dry_run` nothing is written; the result says what would happen.
    """
    root = Path(root)
    if not root.is_dir():
        raise NotADirectoryError(f"not a folder: {root}")
    prefix = source_key(root, "")
    existing = {
        doc.source_path: doc
        for doc in session.scalars(
            select(Document).where(Document.source_path.startswith(prefix, autoescape=True))
        )
    }
    result = SyncResult()
    seen: set[str] = set()

    for relative, path in scan(root):
        key = source_key(root, relative)
        seen.add(key)
        try:
            if path.stat().st_size > ingest.MAX_UPLOAD_BYTES:
                raise ingest.FileTooLarge(f"larger than {ingest.MAX_UPLOAD_BYTES} bytes")
            data = path.read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            level = policy.folder_level(relative)
            doc = existing.get(key)
            if doc is not None and doc.content_sha256 == digest:
                if doc.level == level:
                    result.unchanged.append(relative)
                    continue
                result.relabelled.append(relative)
                if not dry_run:
                    with session.begin_nested():
                        doc.level = level
                        session.execute(
                            update(Chunk).where(Chunk.document_id == doc.id).values(level=level)
                        )
                continue
            (result.updated if doc is not None else result.added).append(relative)
            if dry_run:
                continue
            with session.begin_nested():
                if doc is not None:
                    session.delete(doc)
                    session.flush()
                ingest.add_document(
                    session,
                    title=path.stem,
                    filename=path.name,
                    mime=None,
                    data=data,
                    level=level,
                    uploader=None,
                    max_level=policy.max_level,
                    source_path=key,
                    content_sha256=digest,
                )
        except (ingest.IngestError, OSError) as exc:
            for bucket in (result.added, result.updated, result.relabelled):
                if bucket and bucket[-1] == relative:
                    bucket.pop()
            result.failed.append((relative, str(exc)))
            log.warning("sync: %s: %s", relative, exc)

    for key, doc in existing.items():
        if key in seen:
            continue
        result.removed.append(key[len(prefix) :])
        if not dry_run:
            session.delete(doc)
    session.flush()
    return result
