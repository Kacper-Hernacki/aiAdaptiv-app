"""Model routing and completion via the LiteLLM *library* (core functions only).

License note: only `litellm.completion`, `litellm.completion_cost` and
`litellm.ModelResponse` from MIT-licensed core LiteLLM are used. Never import
from LiteLLM's `enterprise/` directory or the `litellm-enterprise` package.

Routing
-------
`route(policy, effective_level, requested=None) -> ModelConfig`

- `requested` names a policy model whose `max_level >= effective_level`:
  that model.
- `requested` names a policy model with too little clearance, or is None: the
  first model in policy order (order = preference) whose
  `max_level >= effective_level`.
- No model qualifies: `NoApprovedModel`.
- `requested` is not a model name in the policy: `UnknownModel`. It is never
  silently replaced, so a typo cannot quietly send a question to some other
  (possibly external) model the caller did not choose.

Both exceptions derive from `RoutingError`.

Completion
----------
`complete(spec, messages, **kw) -> Completion(text, prompt_tokens,
completion_tokens, cost_usd: Decimal, model)`. `model` is the policy name
(`spec.name`). Cost: if the policy sets `input_cost_per_1k` or
`output_cost_per_1k` (an unset one counts as 0), cost = tokens/1000 * price;
otherwise `litellm.completion_cost(completion_response=...)`; any failure
there (unknown model, no pricing) gives 0. Cost is rounded to 6 decimals,
matching `RequestLog.cost_usd` (Numeric(12, 6)).

Offline / mock models
---------------------
A policy model whose `litellm_model` starts with `mock/` (e.g.
`litellm_model: mock/offline`) never touches the network: `complete` passes
LiteLLM's `mock_response` (default `MOCK_REPLY`; override per call with
`complete(spec, msgs, mock_response="...")`). Any other model also accepts a
`mock_response=` kwarg, which LiteLLM honours without a network call. Mock
models have no price in LiteLLM, so they cost 0 unless the policy sets prices.

Test seam (transport)
---------------------
Every call goes through one module-level *transport*, a callable taking the
keyword arguments of `litellm.completion` (`model`, `messages`, `api_base`
when set, plus extras) and returning a `litellm.ModelResponse` (or the same
shape as a dict). Default: `litellm.completion`.

    from aiadaptiv import llm

    with llm.capture(reply="canned answer") as rec:
        answer = chat.answer(...)            # anything that calls llm.complete
    rec.calls          # list of kwargs dicts, one per model call (deep-copied)
    rec.messages       # messages of the last call
    rec.all_text()     # every message content of every call, joined
    rec.models         # litellm model names called, in order

`capture(...)` is `use_transport(RecordingTransport(...))`. Lower level:
`set_transport(fn)` returns the previous transport (`set_transport(None)`
restores the default) and `use_transport(fn)` is the context-manager form.
The transport is a plain module global (not a ContextVar) on purpose, so it
also applies to requests served by FastAPI's TestClient in another thread.
"""

from __future__ import annotations

import copy
import logging
import os
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

# Use the price map bundled with litellm instead of fetching it from GitHub at
# import time: keeps startup offline and private. Only effective if litellm
# has not been imported yet; set the variable yourself to override.
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

import litellm  # noqa: E402

from aiadaptiv.config import ModelConfig, Policy  # noqa: E402

log = logging.getLogger(__name__)

litellm.suppress_debug_info = True

ModelSpec = ModelConfig  # the routed model is the policy entry itself

MOCK_PREFIX = "mock/"
MOCK_REPLY = "This is a mock answer (offline mode)."
_CENTS6 = Decimal("0.000001")

Transport = Callable[..., Any]
Message = Mapping[str, Any]


# ---- routing ---------------------------------------------------------------
class RoutingError(Exception):
    """No model can be used for this request."""


class NoApprovedModel(RoutingError):
    def __init__(self, effective_level: int) -> None:
        self.effective_level = effective_level
        super().__init__(f"no approved model may see documents at level {effective_level}")


class UnknownModel(RoutingError):
    def __init__(self, name: str, known: Sequence[str]) -> None:
        self.name = name
        self.known = list(known)
        super().__init__(f"unknown model {name!r}; known: {self.known}")


def route(policy: Policy, effective_level: int, requested: str | None = None) -> ModelConfig:
    """Pick the model for a prompt whose most sensitive content is `effective_level`."""
    if requested is not None:
        spec = policy.model(requested)
        if spec is None:
            raise UnknownModel(requested, [m.name for m in policy.models])
        if spec.max_level >= effective_level:
            return spec
        log.info(
            "model %s (max_level %d) may not see level %d; falling back",
            spec.name,
            spec.max_level,
            effective_level,
        )
    for spec in policy.models:
        if spec.max_level >= effective_level:
            return spec
    raise NoApprovedModel(effective_level)


# ---- transport -------------------------------------------------------------
def _default_transport(**kwargs: Any) -> Any:
    return litellm.completion(**kwargs)


_transport: Transport = _default_transport


def get_transport() -> Transport:
    return _transport


def set_transport(fn: Transport | None) -> Transport:
    """Install `fn` as the transport (None = `litellm.completion`). Returns the previous one."""
    global _transport
    previous = _transport
    _transport = fn if fn is not None else _default_transport
    return previous


@contextmanager
def use_transport[T: Transport](fn: T) -> Iterator[T]:
    previous = set_transport(fn)
    try:
        yield fn
    finally:
        set_transport(previous)


def make_response(
    text: str, *, model: str = "mock", prompt_tokens: int = 10, completion_tokens: int = 20
) -> litellm.ModelResponse:
    """A `litellm.ModelResponse` built locally (no network)."""
    return litellm.ModelResponse(
        model=model,
        choices=[
            {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": text}}
        ],
        usage={
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
    )


@dataclass
class RecordingTransport:
    """Records every call and returns a canned reply; never touches the network.

    `reply` may be a string or a callable `(kwargs) -> str` (e.g. to answer
    based on the messages).
    """

    reply: str | Callable[[dict[str, Any]], str] = MOCK_REPLY
    prompt_tokens: int = 10
    completion_tokens: int = 20
    calls: list[dict[str, Any]] = field(default_factory=list)

    def __call__(self, **kwargs: Any) -> litellm.ModelResponse:
        recorded = copy.deepcopy(kwargs)
        self.calls.append(recorded)
        text = self.reply(recorded) if callable(self.reply) else self.reply
        return make_response(
            text,
            model=str(kwargs.get("model", "mock")),
            prompt_tokens=self.prompt_tokens,
            completion_tokens=self.completion_tokens,
        )

    @property
    def messages(self) -> list[dict[str, Any]]:
        """Messages of the last call (empty list if none)."""
        return self.calls[-1]["messages"] if self.calls else []

    @property
    def models(self) -> list[str]:
        return [c.get("model", "") for c in self.calls]

    def all_text(self) -> str:
        """Every message content sent in every call, newline-joined."""
        parts: list[str] = []
        for call in self.calls:
            for msg in call.get("messages", []):
                content = msg.get("content")
                if isinstance(content, str):
                    parts.append(content)
                elif content is not None:  # multi-part content
                    parts.append(repr(content))
        return "\n".join(parts)


@contextmanager
def capture(
    reply: str | Callable[[dict[str, Any]], str] = MOCK_REPLY,
    *,
    prompt_tokens: int = 10,
    completion_tokens: int = 20,
) -> Iterator[RecordingTransport]:
    """Context manager: record all model calls and answer with `reply`."""
    with use_transport(RecordingTransport(reply, prompt_tokens, completion_tokens)) as rec:
        yield rec


# ---- completion ------------------------------------------------------------
@dataclass(frozen=True)
class Completion:
    text: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: Decimal
    model: str  # policy model name


def is_mock(spec: ModelConfig) -> bool:
    return spec.litellm_model.startswith(MOCK_PREFIX)


def complete(
    spec: ModelConfig, messages: Sequence[Message], *, api_key: str | None = None, **kw: Any
) -> Completion:
    """Call the model through the current transport and price the result.

    `api_key`: a key stored in the app (step 14, `settings_store.api_key_for`),
    passed to LiteLLM for this call only. Without it LiteLLM reads the
    provider's environment variable (OPENAI_API_KEY, ...). Never logged.
    """
    kwargs: dict[str, Any] = {"model": spec.litellm_model, "messages": [dict(m) for m in messages]}
    if spec.api_base:
        kwargs["api_base"] = spec.api_base
    if api_key:
        kwargs["api_key"] = api_key
    if is_mock(spec):
        kwargs["custom_llm_provider"] = "openai"  # litellm needs a provider; never contacted
    kwargs.update(kw)
    if is_mock(spec) and kwargs.get("mock_response") is None:
        kwargs["mock_response"] = MOCK_REPLY  # a mock model must never go to the network

    response = _transport(**kwargs)
    text, prompt_tokens, completion_tokens = _parse(response)
    return Completion(
        text=text,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        cost_usd=compute_cost(spec, response, prompt_tokens, completion_tokens),
        model=spec.name,
    )


# Display names for the refusal message and the log ("did not go to OpenAI").
PROVIDER_LABELS = {
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "mistral": "Mistral",
    "azure": "Azure OpenAI",
    "gemini": "Google Gemini",
    "vertex_ai": "Google Vertex AI",
    "bedrock": "AWS Bedrock",
    "groq": "Groq",
    "cohere": "Cohere",
}


def provider_label(spec: ModelConfig) -> str:
    """Who receives the prompt: "OpenAI" for `openai/gpt-4o-mini`, else the model name."""
    prefix = (spec.api_key_ref or spec.litellm_model.split("/", 1)[0]).lower()
    return PROVIDER_LABELS.get(prefix, spec.name)


PING_MESSAGES = [{"role": "user", "content": "Reply with OK."}]


def ping(spec: ModelConfig, *, api_key: str | None = None) -> Completion:
    """One tiny call ("Test key" in the wizard): a fixed prompt, one token back.

    No document text and no user data is sent. Errors propagate; the caller
    must scrub the key from any message it shows (`secrets.scrub`).
    """
    return complete(spec, PING_MESSAGES, api_key=api_key, max_tokens=1)


def compute_cost(
    spec: ModelConfig, response: Any, prompt_tokens: int, completion_tokens: int
) -> Decimal:
    """Policy prices when set, else `litellm.completion_cost`, else 0."""
    if spec.input_cost_per_1k is not None or spec.output_cost_per_1k is not None:
        cost = (
            Decimal(str(spec.input_cost_per_1k or 0)) * prompt_tokens
            + Decimal(str(spec.output_cost_per_1k or 0)) * completion_tokens
        ) / 1000
        return _round(cost)
    try:
        value = litellm.completion_cost(completion_response=response)
        cost = Decimal(str(value or 0))
    except Exception as exc:  # unknown model / no pricing / odd response
        log.debug("litellm.completion_cost failed for %s: %s", spec.litellm_model, exc)
        return Decimal("0.000000")
    if not cost.is_finite() or cost < 0:
        return Decimal("0.000000")
    return _round(cost)


def _round(value: Decimal) -> Decimal:
    return value.quantize(_CENTS6, rounding=ROUND_HALF_UP)


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, Mapping):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _parse(response: Any) -> tuple[str, int, int]:
    choices = _get(response, "choices") or []
    message = _get(choices[0], "message") if choices else None
    text = _get(message, "content") or ""
    usage = _get(response, "usage")
    return (
        str(text),
        int(_get(usage, "prompt_tokens") or 0),
        int(_get(usage, "completion_tokens") or 0),
    )
