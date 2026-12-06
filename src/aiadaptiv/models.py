"""ORM models. Levels are ints (see aiadaptiv.config); a user may read a
document iff `document.level <= user.clearance`."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from aiadaptiv.db import Base
from aiadaptiv.embeddings import EMBEDDING_DIM


def _now() -> datetime:
    return datetime.now(UTC)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    name: Mapped[str | None] = mapped_column(String(200))
    provider: Mapped[str] = mapped_column(String(32))  # microsoft | google | dev | cli
    clearance: Mapped[int] = mapped_column(Integer)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now()
    )

    def __repr__(self) -> str:
        return f"User(id={self.id}, email={self.email!r}, clearance={self.clearance})"


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(300))
    filename: Mapped[str] = mapped_column(String(300))
    mime: Mapped[str] = mapped_column(String(100))
    level: Mapped[int] = mapped_column(Integer, index=True)
    # Nullable: documents added from the CLI have no uploading user.
    uploaded_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now()
    )
    # Set for documents that come from `aiadaptiv sync`: the file's absolute
    # path (POSIX form) and the SHA-256 of its bytes, so a re-sync can skip,
    # update or remove it. NULL for uploads and `docs add`.
    source_path: Mapped[str | None] = mapped_column(String(1024), unique=True)
    content_sha256: Mapped[str | None] = mapped_column(String(64))

    uploader: Mapped[User | None] = relationship()
    chunks: Mapped[list[Chunk]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="Chunk.ordinal",
    )


class Chunk(Base):
    __tablename__ = "chunks"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    # Copied from the document so the access filter is a WHERE on this table.
    level: Mapped[int] = mapped_column(Integer, index=True)
    ordinal: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    # No ANN index on purpose: an exact scan is fast at MVP sizes and, unlike
    # HNSW with a WHERE filter, never returns fewer than k allowed rows.
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM))

    document: Mapped[Document] = relationship(back_populates="chunks")


class RequestLog(Base):
    __tablename__ = "request_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now(), index=True
    )
    # Nullable so log rows survive user deletion.
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    question_redacted: Mapped[str] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(String(200))
    effective_level: Mapped[int] = mapped_column(Integer, default=0)
    document_ids: Mapped[list[Any]] = mapped_column(JSON, default=list)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"))
    redactions: Mapped[int] = mapped_column(Integer, default=0)
    # ok | budget_exceeded | no_model | error | withheld (step 14: not sent to
    # an external model; `error` then holds the provider and the documents).
    status: Mapped[str] = mapped_column(String(32))
    error: Mapped[str | None] = mapped_column(Text)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)


class LeakTestRun(Base):
    """One in-app leak test (`aiadaptiv.leaktest`). `result` holds the full
    result dict (the contract for the PDF report); the columns repeat the
    headline numbers so runs can be listed without reading the JSON."""

    __tablename__ = "leak_test_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    mode: Mapped[str] = mapped_column(String(32))  # sample | my_documents
    status: Mapped[str] = mapped_column(String(16))  # passed | leak | inconclusive
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now(), index=True
    )
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    leaks: Mapped[int] = mapped_column(Integer, default=0)
    started_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    result: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    def to_dict(self) -> dict[str, Any]:
        return {**(self.result or {}), "id": self.id}


class AppSetting(Base):
    """A setting changed in the app (first-run wizard, settings page; step 14).

    One row per key; the primary key also makes the setup claim a single
    insert that cannot succeed twice. Secrets in `value` are Fernet tokens
    (`aiadaptiv.secrets`), never plaintext. See `aiadaptiv.settings_store`.
    """

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, server_default=func.now()
    )
