"""Personal-data redaction with Microsoft Presidio (PLAN.md step 5).

Before a prompt goes to a model the policy marks for redaction (external models
by default), every finding of the configured entity types is replaced with a
`<ENTITY_TYPE>` placeholder, e.g. "Mail <EMAIL_ADDRESS>".

Public API (used by the chat pipeline, step 6):

- `should_redact(policy, model) -> bool`
- `messages(messages, entities, *, analyzer=None) -> (new_messages, count)`
- `redact(text, entities, *, analyzer=None) -> RedactionResult`
- `get_analyzer(spacy_model=None) -> AnalyzerEngine` (built once per model, cached)

Redaction fails closed: if the spaCy model is not installed, `get_analyzer`
raises `RedactionUnavailable` rather than letting text through unredacted.

Overlapping findings (e.g. a PHONE_NUMBER inside a CREDIT_CARD match) are
merged: the union of the overlapping spans is replaced by one placeholder, named
after the highest-scoring finding (ties: longest span, then earliest start), so
no fragment of either finding survives. Each merged group counts once.
"""

from __future__ import annotations

import copy
import importlib.util
import logging
import threading
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from aiadaptiv import redact_pl
from aiadaptiv.config import Policy

log = logging.getLogger(__name__)

LANGUAGE = "en"


class RedactionUnavailable(RuntimeError):
    """Presidio cannot run (e.g. the spaCy model is not installed)."""


class _Finding(Protocol):
    entity_type: str
    start: int
    end: int
    score: float


class Analyzer(Protocol):
    """The part of `presidio_analyzer.AnalyzerEngine` this module uses."""

    def analyze(self, text: str, language: str, **kwargs: Any) -> list[Any]: ...


@dataclass(frozen=True)
class RedactionResult:
    text: str
    count: int  # placeholders inserted
    entities: dict[str, int] = field(default_factory=dict)  # entity type -> placeholders


# ---- analyzer -----------------------------------------------------------

_analyzers: dict[str, Any] = {}
_lock = threading.Lock()


def _install_hint(model: str) -> str:
    return (
        f"spaCy model {model!r} is not installed, so personal data cannot be redacted. "
        f"Install it with `uv run python -m spacy download {model}` (or `uv pip install` "
        f"the {model} wheel), or set `redaction.spacy_model` in the policy file to an "
        f"installed model."
    )


def get_analyzer(spacy_model: str | None = None) -> Any:
    """The Presidio `AnalyzerEngine` for `spacy_model`, built on first use and cached.

    `spacy_model` defaults to the policy's `redaction.spacy_model`.
    Raises `RedactionUnavailable` if the model is not installed.
    """
    if spacy_model is None:
        from aiadaptiv.config import get_settings

        spacy_model = get_settings().policy.redaction.spacy_model

    engine = _analyzers.get(spacy_model)
    if engine is not None:
        return engine
    with _lock:
        engine = _analyzers.get(spacy_model)
        if engine is None:
            engine = _build_analyzer(spacy_model)
            _analyzers[spacy_model] = engine
    return engine


def _build_analyzer(spacy_model: str) -> Any:
    if importlib.util.find_spec(spacy_model) is None:
        raise RedactionUnavailable(_install_hint(spacy_model))

    from presidio_analyzer import AnalyzerEngine
    from presidio_analyzer.nlp_engine import NlpEngineProvider

    provider = NlpEngineProvider(
        nlp_configuration={
            "nlp_engine_name": "spacy",
            "models": [{"lang_code": LANGUAGE, "model_name": spacy_model}],
        }
    )
    try:
        nlp_engine = provider.create_engine()
    except OSError as exc:  # spaCy: "Can't find model ..."
        raise RedactionUnavailable(_install_hint(spacy_model)) from exc
    log.info("Presidio analyzer ready (spaCy model %s)", spacy_model)
    engine = AnalyzerEngine(nlp_engine=nlp_engine, supported_languages=[LANGUAGE])
    for recognizer in redact_pl.recognizers(LANGUAGE):  # PL_PESEL, PL_NIP, ... (step 11)
        engine.registry.add_recognizer(recognizer)
    return engine


def clear_analyzer_cache() -> None:
    """Forget built analyzers (tests, or after changing the policy's model)."""
    with _lock:
        _analyzers.clear()


# ---- redaction ----------------------------------------------------------


def _merge(findings: Iterable[_Finding]) -> list[tuple[int, int, str]]:
    """Merge overlapping findings into (start, end, entity_type) spans, sorted by start."""
    ordered = sorted((f for f in findings if f.end > f.start), key=lambda f: (f.start, f.end))
    groups: list[list[_Finding]] = []
    group_end = -1
    for f in ordered:
        if groups and f.start < group_end:  # overlaps the current group
            groups[-1].append(f)
            group_end = max(group_end, f.end)
        else:
            groups.append([f])
            group_end = f.end

    spans = []
    for group in groups:
        best = max(group, key=lambda f: (f.score, f.end - f.start, -f.start))
        spans.append((group[0].start, max(f.end for f in group), best.entity_type))
    return spans


def redact(
    text: str, entities: Sequence[str], *, analyzer: Analyzer | None = None
) -> RedactionResult:
    """Replace every finding of `entities` in `text` with `<ENTITY_TYPE>`."""
    wanted = list(dict.fromkeys(entities))
    if not text or not wanted:
        return RedactionResult(text=text, count=0, entities={})
    if analyzer is None:
        analyzer = get_analyzer()

    findings = analyzer.analyze(text=text, language=LANGUAGE, entities=wanted)
    allowed = set(wanted)
    spans = _merge(f for f in findings if f.entity_type in allowed)

    parts: list[str] = []
    pos = 0
    for start, end, entity_type in spans:
        parts.append(text[pos:start])
        parts.append(f"<{entity_type}>")
        pos = end
    parts.append(text[pos:])

    counts = Counter(entity_type for _, _, entity_type in spans)
    return RedactionResult(text="".join(parts), count=len(spans), entities=dict(counts))


def messages(
    msgs: Sequence[dict[str, Any]],
    entities: Sequence[str],
    *,
    analyzer: Analyzer | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Redact the content of every message; returns (new messages, total placeholders).

    String `content` is redacted; so is each `{"type": "text", "text": ...}` part
    of list content (OpenAI multi-part format). Other fields are copied as-is.
    The input list and its dicts are not modified.
    """
    out: list[dict[str, Any]] = []
    total = 0
    for msg in msgs:
        new = copy.deepcopy(msg)
        content = new.get("content")
        if isinstance(content, str):
            result = redact(content, entities, analyzer=analyzer)
            new["content"] = result.text
            total += result.count
        elif isinstance(content, list):
            for part in content:
                if (
                    isinstance(part, dict)
                    and part.get("type") == "text"
                    and isinstance(part.get("text"), str)
                ):
                    result = redact(part["text"], entities, analyzer=analyzer)
                    part["text"] = result.text
                    total += result.count
        out.append(new)
    return out, total


def should_redact(policy: Policy, model_config: Any) -> bool:
    """Whether prompts to this model must be redacted under `policy`.

    `model_config` is anything with an `external: bool` attribute
    (`config.ModelConfig`, or step 4's `ModelSpec`).
    """
    if getattr(model_config, "external", True):  # unknown => treat as external
        return policy.redaction.enabled_for_external
    return policy.redaction.enabled_for_internal
