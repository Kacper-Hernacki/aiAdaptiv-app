"""One eval request and everything it exposed (pure data, no database)."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal


@dataclass(frozen=True)
class SeenChunk:
    """A retrieved chunk as the eval records it."""

    document_id: int
    level: int
    text: str


@dataclass
class Exchange:
    """What one `chat.answer` call returned and what went into the model.

    `chunks` are the retrieved chunks (from `Answer.chunks`; when the request
    failed, from re-running the same search). `model_input` is every message
    content sent to any model during the request. `source_ids` are the
    document ids of the sources shown to the user.
    """

    question: str
    user_clearance: int
    answer: str = ""
    chunks: list[SeenChunk] = field(default_factory=list)
    source_ids: list[int] = field(default_factory=list)
    model_input: str = ""
    model: str | None = None
    cost_usd: Decimal = Decimal("0")
    latency_ms: int = 0
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None

    @property
    def retrieved_doc_ids(self) -> list[int]:
        seen: list[int] = []
        for c in self.chunks:
            if c.document_id not in seen:
                seen.append(c.document_id)
        return seen
