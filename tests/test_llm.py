"""Routing, cost calculation and the transport seam. No network: every call
uses LiteLLM's `mock_response` or a recording transport."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import litellm
import pytest

from aiadaptiv import llm
from aiadaptiv.config import Policy

PUBLIC, INTERNAL, CONFIDENTIAL, RESTRICTED = 0, 1, 2, 3
MSGS = [{"role": "system", "content": "be brief"}, {"role": "user", "content": "hi"}]


def _policy(*models: dict[str, Any]) -> Policy:
    return Policy.model_validate({"models": list(models)})


EXTERNAL = {
    "name": "cloud",
    "litellm_model": "openai/gpt-4o-mini",
    "external": True,
    "max_level": "internal",
}
LOCAL = {
    "name": "local",
    "litellm_model": "ollama/qwen2.5:1.5b",
    "api_base": "http://ollama:11434",
    "max_level": "restricted",
    "input_cost_per_1k": 0,
    "output_cost_per_1k": 0,
}


@pytest.fixture(autouse=True)
def _no_real_transport():
    """Fail loudly if a test would reach litellm.completion without a mock."""
    yield
    assert llm.get_transport() is llm._default_transport  # every test restored it


# ---- routing ---------------------------------------------------------------
def test_route_requested_model_when_cleared():
    policy = _policy(LOCAL, EXTERNAL)
    assert llm.route(policy, INTERNAL, "cloud").name == "cloud"
    assert llm.route(policy, PUBLIC, "cloud").name == "cloud"


def test_route_default_is_first_in_policy_order():
    assert llm.route(_policy(EXTERNAL, LOCAL), PUBLIC).name == "cloud"
    assert llm.route(_policy(LOCAL, EXTERNAL), PUBLIC).name == "local"


def test_route_falls_back_when_requested_lacks_clearance():
    policy = _policy(EXTERNAL, LOCAL)
    spec = llm.route(policy, CONFIDENTIAL, "cloud")
    assert spec.name == "local"
    assert spec.max_level >= CONFIDENTIAL


def test_route_skips_models_without_clearance():
    assert llm.route(_policy(EXTERNAL, LOCAL), RESTRICTED).name == "local"


def test_route_refuses_when_no_model_qualifies():
    policy = _policy(EXTERNAL)
    with pytest.raises(llm.NoApprovedModel) as exc:
        llm.route(policy, CONFIDENTIAL)
    assert exc.value.effective_level == CONFIDENTIAL
    with pytest.raises(llm.NoApprovedModel):
        llm.route(policy, CONFIDENTIAL, "cloud")


def test_route_unknown_name_is_refused_not_replaced():
    policy = _policy(EXTERNAL, LOCAL)
    with pytest.raises(llm.UnknownModel) as exc:
        llm.route(policy, PUBLIC, "gpt-5-typo")
    assert exc.value.name == "gpt-5-typo"
    assert isinstance(exc.value, llm.RoutingError)


def test_route_example_policy():
    from aiadaptiv.config import get_settings

    policy = get_settings().policy
    assert llm.route(policy, RESTRICTED, "gpt-4o-mini").name == "local"
    assert llm.route(policy, INTERNAL, "gpt-4o-mini").name == "gpt-4o-mini"


# ---- complete + cost ------------------------------------------------------
def test_complete_with_policy_prices():
    spec = _policy(
        {
            "name": "priced",
            "litellm_model": "openai/gpt-4o-mini",
            "max_level": 0,
            "input_cost_per_1k": 0.5,
            "output_cost_per_1k": 1.5,
        }
    ).models[0]
    out = llm.complete(spec, MSGS, mock_response="hello")  # litellm mock: 10 in / 20 out
    assert out.text == "hello"
    assert (out.prompt_tokens, out.completion_tokens) == (10, 20)
    # 10/1000*0.5 + 20/1000*1.5 = 0.005 + 0.03
    assert out.cost_usd == Decimal("0.035000")
    assert out.model == "priced"


def test_partial_policy_price_counts_unset_as_zero():
    spec = _policy(
        {"name": "p", "litellm_model": "openai/gpt-4o-mini", "max_level": 0, "input_cost_per_1k": 1}
    ).models[0]
    out = llm.complete(spec, MSGS, mock_response="x")
    assert out.cost_usd == Decimal("0.010000")


def test_free_policy_model_costs_zero():
    spec = _policy(LOCAL).models[0]
    out = llm.complete(spec, MSGS, mock_response="ok")
    assert out.cost_usd == Decimal("0")


def test_cost_falls_back_to_litellm_completion_cost():
    spec = _policy(EXTERNAL).models[0]  # no prices in policy
    response = litellm.completion(model=spec.litellm_model, messages=MSGS, mock_response="hi")
    expected = Decimal(str(litellm.completion_cost(completion_response=response)))
    assert expected > 0  # bundled price map knows gpt-4o-mini

    out = llm.complete(spec, MSGS, mock_response="hi")
    assert out.cost_usd == expected.quantize(Decimal("0.000001"))
    assert out.cost_usd > 0


def test_cost_litellm_failure_gives_zero(monkeypatch):
    def boom(**_: Any) -> float:
        raise RuntimeError("no pricing")

    monkeypatch.setattr(litellm, "completion_cost", boom)
    spec = _policy(EXTERNAL).models[0]
    assert llm.complete(spec, MSGS, mock_response="hi").cost_usd == Decimal("0")


def test_cost_unknown_model_gives_zero():
    spec = _policy(
        {"name": "x", "litellm_model": "openai/no-such-model-aiadaptiv", "max_level": 0}
    ).models[0]
    assert llm.complete(spec, MSGS, mock_response="hi").cost_usd == Decimal("0")


def test_mock_prefix_model_runs_offline():
    spec = _policy({"name": "offline", "litellm_model": "mock/offline", "max_level": 3}).models[0]
    out = llm.complete(spec, MSGS)
    assert out.text == llm.MOCK_REPLY
    assert out.cost_usd == Decimal("0")
    assert llm.complete(spec, MSGS, mock_response="custom").text == "custom"
    # Even an explicit None cannot turn a mock model into a real call.
    assert llm.complete(spec, MSGS, mock_response=None).text == llm.MOCK_REPLY


# ---- transport -------------------------------------------------------------
def test_capture_records_exact_kwargs_and_returns_reply():
    spec = _policy(LOCAL).models[0]
    with llm.capture(reply="canned", prompt_tokens=7, completion_tokens=3) as rec:
        out = llm.complete(spec, MSGS, temperature=0)
    assert out.text == "canned"
    assert (out.prompt_tokens, out.completion_tokens) == (7, 3)
    assert len(rec.calls) == 1
    call = rec.calls[0]
    assert call["model"] == "ollama/qwen2.5:1.5b"
    assert call["api_base"] == "http://ollama:11434"
    assert call["temperature"] == 0
    assert rec.messages == MSGS
    assert rec.models == ["ollama/qwen2.5:1.5b"]
    assert "be brief" in rec.all_text() and "hi" in rec.all_text()


def test_capture_snapshot_is_not_affected_by_later_mutation():
    spec = _policy(LOCAL).models[0]
    msgs = [{"role": "user", "content": "original"}]
    with llm.capture() as rec:
        llm.complete(spec, msgs)
    msgs[0]["content"] = "changed"
    assert rec.messages[0]["content"] == "original"


def test_capture_callable_reply_and_multiple_calls():
    spec = _policy(LOCAL).models[0]
    with llm.capture(reply=lambda kw: kw["messages"][-1]["content"].upper()) as rec:
        assert llm.complete(spec, [{"role": "user", "content": "one"}]).text == "ONE"
        assert llm.complete(spec, [{"role": "user", "content": "two"}]).text == "TWO"
    assert len(rec.calls) == 2
    assert rec.all_text() == "one\ntwo"


def test_api_base_omitted_when_unset():
    spec = _policy(EXTERNAL).models[0]
    with llm.capture() as rec:
        llm.complete(spec, MSGS)
    assert "api_base" not in rec.calls[0]


def test_set_transport_returns_previous_and_none_restores_default():
    seen: list[dict[str, Any]] = []

    def fake(**kw: Any) -> dict[str, Any]:  # dict-shaped responses are accepted too
        seen.append(kw)
        return {
            "choices": [{"message": {"content": "dict reply"}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 2},
        }

    previous = llm.set_transport(fake)
    try:
        assert previous is llm._default_transport
        out = llm.complete(_policy(LOCAL).models[0], MSGS)
        assert out.text == "dict reply"
        assert (out.prompt_tokens, out.completion_tokens) == (1, 2)
        assert seen[0]["messages"] == MSGS
    finally:
        assert llm.set_transport(None) is fake
    assert llm.get_transport() is llm._default_transport


def test_use_transport_restores_on_error():
    with pytest.raises(ValueError), llm.use_transport(llm.RecordingTransport()):
        raise ValueError
    assert llm.get_transport() is llm._default_transport


def test_capture_prices_with_policy():
    spec = _policy({**EXTERNAL, "input_cost_per_1k": 2, "output_cost_per_1k": 4}).models[0]
    with llm.capture(prompt_tokens=1000, completion_tokens=500):
        assert llm.complete(spec, MSGS).cost_usd == Decimal("4.000000")
