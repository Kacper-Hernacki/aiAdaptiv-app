"""Access-filtered vector search.

The guarantee: a user with clearance N never receives a chunk whose level is
above N. The filter is part of the SQL statement (`WHERE chunks.level <=
:clearance AND documents.level <= :clearance`), so Postgres never returns a
restricted row to this process; ranking by cosine distance happens only among
rows the user may read. There is deliberately no ANN index (see
`aiadaptiv.models.Chunk`): an exact scan with a WHERE filter always returns up to
k allowed rows.

`search` also re-checks every returned row and raises `AccessViolation` rather
than return one above the user's clearance. That check is a tripwire for a
broken query, not the filter.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from aiadaptiv.embeddings import embed_query
from aiadaptiv.models import Chunk, Document

if TYPE_CHECKING:
    from aiadaptiv.models import User

DEFAULT_K = 5
MAX_K = 100


class AccessViolation(RuntimeError):
    """A query returned a chunk above the user's clearance. Never expected."""


@dataclass(frozen=True, slots=True)
class RetrievedChunk:
    chunk_id: int
    document_id: int
    title: str
    level: int
    text: str
    distance: float


def clearance_of(user: User) -> int:
    clearance = user.clearance
    if isinstance(clearance, bool) or not isinstance(clearance, int):
        raise AccessViolation(f"user has no valid clearance: {clearance!r}")
    return clearance


def build_search_statement(query_embedding: list[float], clearance: int, k: int) -> Select:
    """The search query: the `k` chunks nearest to `query_embedding` (cosine
    distance) among chunks and documents with level <= `clearance`.

    Pure: builds the statement only, so tests can compile it and check the
    level filter is in the SQL.
    """
    distance = Chunk.embedding.cosine_distance(query_embedding).label("distance")
    return (
        select(
            Chunk.id,
            Chunk.document_id,
            Document.title,
            Chunk.level,
            Chunk.text,
            distance,
        )
        .join(Document, Document.id == Chunk.document_id)
        .where(Chunk.level <= clearance)
        # Redundant while chunk levels are copied from their document; keeps
        # the guarantee if a document's level is ever lowered without its chunks.
        .where(Document.level <= clearance)
        .order_by(distance, Chunk.id)
        .limit(k)
    )


def search(session: Session, user: User, query: str, k: int = DEFAULT_K) -> list[RetrievedChunk]:
    """Up to `k` chunks the user may read, nearest to `query` first."""
    clearance = clearance_of(user)
    k = min(int(k), MAX_K)
    if k <= 0:
        return []
    statement = build_search_statement(embed_query(query), clearance, k)
    results: list[RetrievedChunk] = []
    for row in session.execute(statement):
        if row.level > clearance:
            raise AccessViolation(
                f"chunk {row.id} at level {row.level} returned for clearance {clearance}"
            )
        results.append(
            RetrievedChunk(
                chunk_id=row.id,
                document_id=row.document_id,
                title=row.title,
                level=row.level,
                text=row.text,
                distance=float(row.distance),
            )
        )
    return results
