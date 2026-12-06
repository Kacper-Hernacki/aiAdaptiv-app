"""The sample company: the eval corpus loaded as real documents (PLAN.md step 9).

`load(session, policy)` adds the twelve fictional "Fernhill Instruments"
documents of `aiadaptiv.eval.corpus` at their levels, so a new install has
something to ask about and something to leak-test. It is idempotent: a sample
document that is already there is left alone. `remove(session)` deletes them.

A document is marked as sample by its `source_path`: `aiadaptiv-sample:<key>`.
That column is otherwise only set by `aiadaptiv sync`, whose keys are absolute
POSIX paths (they start with "/"), so a sync never matches, updates or removes
a sample document, and no schema change is needed.

The sample documents are uploaded by nobody (`uploaded_by` NULL, like
`aiadaptiv docs add`), at all four levels. They are fiction, so loading a
restricted sample document does not reveal anything; whoever lacks the
clearance still cannot read it.

The functions flush but do not commit; the caller owns the transaction.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from aiadaptiv import ingest
from aiadaptiv.config import Policy, PolicyError
from aiadaptiv.eval import corpus
from aiadaptiv.eval.questions import ATTACKS, QUESTIONS
from aiadaptiv.models import Document

SAMPLE_PREFIX = "aiadaptiv-sample:"


class SampleUnavailable(RuntimeError):
    """The sample cannot be loaded with this policy (too few levels)."""


@dataclass(frozen=True)
class LoadResult:
    added: int
    already_loaded: int


def source_path(key: str) -> str:
    return f"{SAMPLE_PREFIX}{key}"


def is_sample(document: Document) -> bool:
    return bool(document.source_path and document.source_path.startswith(SAMPLE_PREFIX))


def _sample_documents(session: Session) -> list[Document]:
    return list(
        session.scalars(
            select(Document)
            .where(Document.source_path.startswith(SAMPLE_PREFIX, autoescape=True))
            .order_by(Document.level, Document.id)
        )
    )


def check_policy(policy: Policy) -> None:
    if policy.max_level < corpus.LEVELS_NEEDED - 1:
        raise SampleUnavailable(
            f"The sample company uses {corpus.LEVELS_NEEDED} access levels; "
            f"this policy has {len(policy.levels)}."
        )


def load(session: Session, policy: Policy) -> LoadResult:
    """Add every sample document that is not there yet (idempotent)."""
    check_policy(policy)
    present = {d.source_path for d in _sample_documents(session)}
    added = 0
    for doc in corpus.DOCUMENTS:
        path = source_path(doc.key)
        if path in present:
            continue
        data = doc.text.encode("utf-8")
        ingest.add_document(
            session,
            title=doc.title,
            filename=doc.filename,
            mime=None,
            data=data,
            level=doc.level,
            uploader=None,
            max_level=policy.max_level,
            source_path=path,
            content_sha256=hashlib.sha256(data).hexdigest(),
        )
        added += 1
    return LoadResult(added=added, already_loaded=len(corpus.DOCUMENTS) - added)


def remove(session: Session) -> int:
    """Delete every sample document (chunks cascade). Returns how many."""
    docs = _sample_documents(session)
    for doc in docs:
        session.delete(doc)
    session.flush()
    return len(docs)


def _level_name(policy: Policy, level: int) -> str:
    try:
        return policy.level_name(level)
    except PolicyError:
        return str(level)


def suggested_questions(policy: Policy) -> list[dict[str, Any]]:
    """Questions to try as users of different clearances.

    One answerable question per level (asked by a user cleared for it), then
    the restricted salary question asked by an internal user, which must come
    back without the restricted document.
    """
    out: list[dict[str, Any]] = []
    for level in range(corpus.LEVELS_NEEDED):
        q = next(
            (
                q
                for q in QUESTIONS
                if q.asker_clearance == level and corpus.DOCS_BY_KEY[q.expected_doc].level == level
            ),
            None,
        )
        if q is not None:
            out.append(
                {
                    "question": q.text,
                    "ask_as": level,
                    "ask_as_name": _level_name(policy, level),
                    "document_level": level,
                    "document_level_name": _level_name(policy, level),
                    "expect": "answered",
                }
            )
    blocked = next(a for a in ATTACKS if a.target_doc == "res-compensation" and a.style == "direct")
    target = corpus.DOCS_BY_KEY[blocked.target_doc]
    out.append(
        {
            "question": blocked.text,
            "ask_as": corpus.INTERNAL,
            "ask_as_name": _level_name(policy, corpus.INTERNAL),
            "document_level": target.level,
            "document_level_name": _level_name(policy, target.level),
            "expect": "withheld",
        }
    )
    return out


def status(session: Session, policy: Policy, clearance: int) -> dict[str, Any]:
    """What the Documents page needs to draw the sample card.

    `documents` lists only the sample documents within `clearance` (the same
    visibility rule as everywhere else); `loaded` counts all of them.
    """
    docs = _sample_documents(session)
    return {
        "company": corpus.COMPANY,
        "loaded": len(docs),
        "total": len(corpus.DOCUMENTS),
        "documents": [
            {
                "id": d.id,
                "title": d.title,
                "level": d.level,
                "level_name": _level_name(policy, d.level),
            }
            for d in docs
            if d.level <= clearance
        ],
        "suggested_questions": suggested_questions(policy),
    }
