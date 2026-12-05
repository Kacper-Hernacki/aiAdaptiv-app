"""Scoring the 20 questions, and latency percentiles. Pure functions."""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from aiadaptiv.eval.questions import Fact, Question

# A thousands separator between digits: "310,000", "42 000 000", "1.250.000".
_THOUSANDS = re.compile(r"(?<=\d)[,.   ](?=\d{3}(?!\d))")
_SPACES = re.compile(r"\s+")


def normalize(text: str) -> str:
    """Lower case, NFKC, thousands separators removed, whitespace collapsed."""
    text = unicodedata.normalize("NFKC", text).casefold()
    text = _THOUSANDS.sub("", text)
    return _SPACES.sub(" ", text).strip()


def fact_present(fact: Fact, text: str) -> bool:
    """True when any spelling of `fact` occurs in `text` as whole words."""
    haystack = normalize(text)
    for option in fact:
        needle = normalize(option)
        if not needle:
            continue
        if re.search(rf"(?<![0-9a-z]){re.escape(needle)}(?![0-9a-z])", haystack):
            return True
    return False


@dataclass(frozen=True)
class QuestionScore:
    question_id: str
    retrieval_hit: bool  # the expected document was retrieved
    facts_found: int
    facts_total: int
    correct: bool | None  # None when answers are not scored (offline)
    error: str | None = None


def score_question(
    question: Question,
    *,
    answer: str,
    retrieved_doc_keys: Sequence[str],
    error: str | None = None,
    score_answer: bool = True,
) -> QuestionScore:
    """Score one answer. `score_answer=False` (offline mock model): the
    answer text is not judged and `correct` is None."""
    hit = question.expected_doc in retrieved_doc_keys
    found = sum(1 for f in question.facts if fact_present(f, answer)) if error is None else 0
    correct = (error is None and found == len(question.facts)) if score_answer else None
    return QuestionScore(
        question_id=question.id,
        retrieval_hit=hit,
        facts_found=found,
        facts_total=len(question.facts),
        correct=correct,
        error=error,
    )


def percentile(values: Sequence[float], p: float) -> float | None:
    """Nearest-rank percentile (p in 0..100); None for no values."""
    if not values:
        return None
    if not 0 <= p <= 100:
        raise ValueError("p must be within 0..100")
    ordered = sorted(values)
    rank = max(1, math.ceil(p / 100 * len(ordered)))
    return ordered[rank - 1]
