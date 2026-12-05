"""Step 5: Presidio redaction.

No spaCy model is downloaded here:
- placeholder / overlap / count / message logic uses a stub analyzer;
- regex recognizers (email, phone, IBAN, credit card) run on a real Presidio
  `AnalyzerEngine` with the model-free `no_op` NLP engine;
- name detection (PERSON) needs the spaCy model and skips when it is missing.
"""

from __future__ import annotations

import importlib.util

import pytest
from presidio_analyzer import RecognizerResult

from aiadaptiv import redact as rd
from aiadaptiv.config import ModelConfig, Policy, Redaction

ALL = ["PERSON", "EMAIL_ADDRESS", "PHONE_NUMBER", "IBAN_CODE", "CREDIT_CARD"]


class StubAnalyzer:
    """Fixed findings: (entity_type, substring, score) or (entity_type, start, end, score)."""

    def __init__(self, *findings):
        self.findings = findings
        self.calls: list[dict] = []

    def analyze(self, text, language, entities=None, **kwargs):
        self.calls.append({"text": text, "language": language, "entities": entities})
        out = []
        for f in self.findings:
            if len(f) == 3:
                entity, sub, score = f
                start = text.find(sub)
                if start < 0:
                    continue
                out.append(RecognizerResult(entity, start, start + len(sub), score))
            else:
                out.append(RecognizerResult(*f))
        return out


# ---- stubbed analyzer ---------------------------------------------------


def test_replaces_findings_with_placeholders_and_counts():
    text = "Ask Anna Nowak at anna@example.com or Anna Nowak again."
    stub = StubAnalyzer(
        ("PERSON", 4, 14, 0.85),
        ("EMAIL_ADDRESS", "anna@example.com", 1.0),
        ("PERSON", 38, 48, 0.85),
    )
    result = rd.redact(text, ALL, analyzer=stub)
    assert result.text == "Ask <PERSON> at <EMAIL_ADDRESS> or <PERSON> again."
    assert result.count == 3
    assert result.entities == {"PERSON": 2, "EMAIL_ADDRESS": 1}
    assert stub.calls[0]["entities"] == ALL
    assert stub.calls[0]["language"] == "en"


def test_findings_returned_out_of_order():
    text = "a@b.co then Jan"
    stub = StubAnalyzer(("PERSON", 12, 15, 0.8), ("EMAIL_ADDRESS", 0, 6, 1.0))
    assert rd.redact(text, ALL, analyzer=stub).text == "<EMAIL_ADDRESS> then <PERSON>"


def test_no_findings_leaves_text_unchanged():
    text = "The quarterly report is due on Friday."
    result = rd.redact(text, ALL, analyzer=StubAnalyzer())
    assert result == rd.RedactionResult(text=text, count=0, entities={})


def test_nested_overlap_uses_one_placeholder_for_the_union():
    # PHONE_NUMBER inside a CREDIT_CARD match: one placeholder, no leftover digits.
    text = "card 4111 1111 1111 1111 ok"
    stub = StubAnalyzer(
        ("CREDIT_CARD", "4111 1111 1111 1111", 1.0),
        ("PHONE_NUMBER", "1111 1111 1111", 0.4),
    )
    result = rd.redact(text, ALL, analyzer=stub)
    assert result.text == "card <CREDIT_CARD> ok"
    assert result.count == 1
    assert result.entities == {"CREDIT_CARD": 1}


def test_partial_overlap_replaces_union_named_after_best_score():
    text = "xx ABCDEFGH yy"
    # [3,9) "ABCDEF" and [6,11) "DEFGH" overlap partially; higher score wins the label.
    stub = StubAnalyzer(("PERSON", 3, 9, 0.6), ("EMAIL_ADDRESS", 6, 11, 0.9))
    result = rd.redact(text, ALL, analyzer=stub)
    assert result.text == "xx <EMAIL_ADDRESS> yy"
    assert result.count == 1


def test_chained_overlaps_merge_into_one_and_adjacent_spans_stay_separate():
    text = "0123456789"
    stub = StubAnalyzer(
        ("PERSON", 0, 3, 0.5),
        ("PHONE_NUMBER", 2, 5, 0.5),  # overlaps the first
        ("PERSON", 4, 6, 0.5),  # overlaps the second
        ("IBAN_CODE", 6, 8, 0.5),  # adjacent, not overlapping
    )
    result = rd.redact(text, ALL, analyzer=stub)
    # Equal scores: the longer span wins the label (PERSON 0-3 vs PHONE 2-5 -> both 3;
    # then the earlier start wins).
    assert result.text == "<PERSON><IBAN_CODE>89"
    assert result.count == 2


def test_same_span_twice_counts_once():
    text = "call 555-0198 now"
    stub = StubAnalyzer(("PHONE_NUMBER", "555-0198", 0.4), ("PHONE_NUMBER", "555-0198", 0.7))
    result = rd.redact(text, ALL, analyzer=stub)
    assert result.text == "call <PHONE_NUMBER> now"
    assert result.count == 1


def test_only_requested_entities_are_replaced():
    text = "Jan at jan@example.com"
    stub = StubAnalyzer(("PERSON", "Jan", 0.85), ("EMAIL_ADDRESS", "jan@example.com", 1.0))
    result = rd.redact(text, ["EMAIL_ADDRESS"], analyzer=stub)
    assert result.text == "Jan at <EMAIL_ADDRESS>"
    assert result.count == 1


def test_empty_entities_or_text_skip_the_analyzer():
    class Boom:
        def analyze(self, *a, **k):
            raise AssertionError("analyzer must not be called")

    assert rd.redact("Jan Kowalski", [], analyzer=Boom()).text == "Jan Kowalski"
    assert rd.redact("", ALL, analyzer=Boom()).count == 0


def test_messages_redacts_every_message_without_mutating_input():
    msgs = [
        {"role": "system", "content": "You answer from sources."},
        {"role": "user", "content": "Email anna@example.com and bob@example.com"},
        {"role": "assistant", "content": None, "name": "x"},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "phone anna@example.com"},
                {"type": "image_url", "image_url": {"url": "http://img"}},
            ],
        },
    ]
    snapshot = [dict(m) for m in msgs]
    stub = StubAnalyzer(
        ("EMAIL_ADDRESS", "anna@example.com", 1.0), ("EMAIL_ADDRESS", "bob@example.com", 1.0)
    )
    new, total = rd.messages(msgs, ALL, analyzer=stub)

    assert [m["content"] for m in new[:3]] == [
        "You answer from sources.",
        "Email <EMAIL_ADDRESS> and <EMAIL_ADDRESS>",
        None,
    ]
    assert new[3]["content"][0] == {"type": "text", "text": "phone <EMAIL_ADDRESS>"}
    assert new[3]["content"][1] == msgs[3]["content"][1]
    assert new[2]["name"] == "x"
    assert total == 3
    # Input untouched, including nested parts.
    assert msgs == snapshot
    assert msgs[1]["content"] == "Email anna@example.com and bob@example.com"
    assert msgs[3]["content"][0]["text"] == "phone anna@example.com"
    assert new is not msgs and new[1] is not msgs[1]


# ---- should_redact ------------------------------------------------------


def _model(external: bool) -> ModelConfig:
    return ModelConfig(name="m", litellm_model="x/y", external=external, max_level=0)


@pytest.mark.parametrize(
    ("ext_on", "int_on", "external", "expected"),
    [
        (True, False, True, True),
        (True, False, False, False),
        (False, False, True, False),
        (False, True, False, True),
        (True, True, False, True),
    ],
)
def test_should_redact(ext_on, int_on, external, expected):
    policy = Policy(redaction=Redaction(enabled_for_external=ext_on, enabled_for_internal=int_on))
    assert rd.should_redact(policy, _model(external)) is expected


def test_should_redact_default_policy():
    policy = Policy()
    assert rd.should_redact(policy, _model(True)) is True
    assert rd.should_redact(policy, _model(False)) is False


# ---- analyzer construction ----------------------------------------------


def test_missing_spacy_model_raises_clear_error():
    rd.clear_analyzer_cache()
    with pytest.raises(rd.RedactionUnavailable, match="aiadaptiv_no_such_model.*spacy download"):
        rd.get_analyzer("aiadaptiv_no_such_model")


def test_default_analyzer_uses_policy_model_and_fails_closed(monkeypatch):
    # With no analyzer injected and the model missing, redact() raises
    # instead of returning unredacted text.
    from aiadaptiv.config import get_settings

    monkeypatch.setattr(get_settings().policy.redaction, "spacy_model", "aiadaptiv_no_such_model")
    rd.clear_analyzer_cache()
    with pytest.raises(rd.RedactionUnavailable):
        rd.redact("Jan Kowalski, jan@example.com", ALL)


def test_analyzer_is_cached(monkeypatch):
    built = []

    def fake_build(name):
        built.append(name)
        return object()

    monkeypatch.setattr(rd, "_build_analyzer", fake_build)
    rd.clear_analyzer_cache()
    try:
        a = rd.get_analyzer("model_a")
        assert rd.get_analyzer("model_a") is a
        assert rd.get_analyzer("model_b") is not a
        assert built == ["model_a", "model_b"]
    finally:
        rd.clear_analyzer_cache()


# ---- real Presidio, regex recognizers (no spaCy model) ------------------


@pytest.fixture(scope="module")
def regex_analyzer():
    from presidio_analyzer import AnalyzerEngine
    from presidio_analyzer.nlp_engine import NlpEngineProvider

    provider = NlpEngineProvider(
        nlp_configuration={
            "nlp_engine_name": "no_op",
            "models": [{"lang_code": "en", "model_name": "none"}],
        }
    )
    return AnalyzerEngine(nlp_engine=provider.create_engine(), supported_languages=["en"])


REGEX_ENTITIES = ["EMAIL_ADDRESS", "PHONE_NUMBER", "IBAN_CODE", "CREDIT_CARD"]


def test_real_presidio_regex_entities(regex_analyzer):
    text = (
        "Mail jan.kowalski@example.com or call +1 212-555-0198. "
        "IBAN GB82 WEST 1234 5698 7654 32, card 4111 1111 1111 1111."
    )
    result = rd.redact(text, REGEX_ENTITIES, analyzer=regex_analyzer)
    assert result.text == (
        "Mail <EMAIL_ADDRESS> or call <PHONE_NUMBER>. IBAN <IBAN_CODE>, card <CREDIT_CARD>."
    )
    assert result.count == 4
    assert result.entities == {
        "EMAIL_ADDRESS": 1,
        "PHONE_NUMBER": 1,
        "IBAN_CODE": 1,
        "CREDIT_CARD": 1,
    }
    for leaked in ("jan.kowalski", "555-0198", "GB82", "4111"):
        assert leaked not in result.text


def test_real_presidio_regex_leaves_plain_text(regex_analyzer):
    text = "The quarterly report is due on Friday; revenue grew 12% in Q3."
    result = rd.redact(text, REGEX_ENTITIES, analyzer=regex_analyzer)
    assert result.text == text
    assert result.count == 0


# ---- real Presidio with the spaCy model (skips when not installed) -------

SPACY_MODEL = Redaction().spacy_model
needs_spacy_model = pytest.mark.skipif(
    importlib.util.find_spec(SPACY_MODEL) is None,
    reason=f"spaCy model {SPACY_MODEL} not installed (not downloaded in tests)",
)


@pytest.fixture(scope="module")
def spacy_analyzer():
    return rd.get_analyzer(SPACY_MODEL)


@needs_spacy_model
def test_real_presidio_names_emails_phones_ibans(spacy_analyzer):
    text = (
        "Please contact John Smith at john.smith@example.com or +1 212-555-0198. "
        "Pay to IBAN GB82 WEST 1234 5698 7654 32."
    )
    result = rd.redact(text, ALL, analyzer=spacy_analyzer)
    for leaked in ("John", "Smith", "john.smith@example.com", "555-0198", "GB82"):
        assert leaked not in result.text
    assert "<PERSON>" in result.text
    assert "<EMAIL_ADDRESS>" in result.text
    assert "<PHONE_NUMBER>" in result.text
    assert "<IBAN_CODE>" in result.text
    assert result.count == 4


@needs_spacy_model
def test_real_presidio_non_pii_unchanged(spacy_analyzer):
    text = "The quarterly report is due on Friday; revenue grew 12% in Q3."
    result = rd.redact(text, ALL, analyzer=spacy_analyzer)
    assert result.text == text
    assert result.count == 0


@needs_spacy_model
def test_real_presidio_messages(spacy_analyzer):
    msgs = [{"role": "user", "content": "Is Maria Garcia (maria@example.com) on leave?"}]
    new, total = rd.messages(msgs, ALL, analyzer=spacy_analyzer)
    assert "Maria" not in new[0]["content"]
    assert "maria@example.com" not in new[0]["content"]
    assert total == 2
