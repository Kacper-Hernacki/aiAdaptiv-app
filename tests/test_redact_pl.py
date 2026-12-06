"""Step 11: Polish identifiers (PESEL, NIP, IBAN, REGON) in Presidio.

No spaCy model is used: the recognisers run on a real Presidio `AnalyzerEngine`
with the model-free `no_op` NLP engine, and directly via their checksum helpers.
Valid numbers are generated here from their checksum rules.
"""

from __future__ import annotations

import datetime as dt

import pytest
from presidio_analyzer import RecognizerResult

from aiadaptiv import redact as rd
from aiadaptiv import redact_pl as pl

# ---- generators ---------------------------------------------------------


def make_pesel(born: dt.date, serial: str = "0123") -> str:
    offset = {18: 80, 19: 0, 20: 20, 21: 40, 22: 60}[born.year // 100]
    body = f"{born.year % 100:02d}{born.month + offset:02d}{born.day:02d}{serial}"
    weights = (1, 3, 7, 9, 1, 3, 7, 9, 1, 3)
    check = (10 - sum(w * int(c) for w, c in zip(weights, body, strict=True)) % 10) % 10
    return body + str(check)


def make_nip(first9: str) -> str:
    weights = (6, 5, 7, 2, 3, 4, 5, 6, 7)
    check = sum(w * int(c) for w, c in zip(weights, first9, strict=True)) % 11
    assert check != 10, "pick another prefix"
    return first9 + str(check)


def make_pl_iban(bban: str) -> str:
    assert len(bban) == 24
    check = 98 - int(bban + "252100") % 97
    return f"PL{check:02d}{bban}"


def spaced_iban(iban: str) -> str:
    body = iban[4:]
    return iban[:4] + " " + " ".join(body[i : i + 4] for i in range(0, 24, 4))


def make_regon9(first8: str) -> str:
    weights = (8, 9, 2, 3, 4, 5, 6, 7)
    return first8 + str(sum(w * int(c) for w, c in zip(weights, first8, strict=True)) % 11 % 10)


def make_regon14(regon9: str, extra4: str = "0001") -> str:
    weights = (2, 4, 8, 5, 0, 9, 7, 3, 6, 1, 2, 4, 8)
    body = regon9 + extra4
    return body + str(sum(w * int(c) for w, c in zip(weights, body, strict=True)) % 11 % 10)


def bump_last(number: str) -> str:
    """Same number with a wrong check digit."""
    return number[:-1] + str((int(number[-1]) + 1) % 10)


PESEL_1980 = make_pesel(dt.date(1980, 5, 17))  # month 05
PESEL_2005 = make_pesel(dt.date(2005, 11, 3), "4567")  # month 31 (2000s)
PESEL_1899 = make_pesel(dt.date(1899, 12, 31), "1111")  # month 92 (1800s)
NIP = make_nip("526104282")
NIP_DASHED = f"{NIP[:3]}-{NIP[3:6]}-{NIP[6:8]}-{NIP[8:]}"
NIP_DASHED_3223 = f"{NIP[:3]}-{NIP[3:5]}-{NIP[5:7]}-{NIP[7:]}"
NIP_SPACED = f"{NIP[:3]} {NIP[3:6]} {NIP[6:8]} {NIP[8:]}"
IBAN = make_pl_iban("109010140000071219812874")
IBAN_SPACED = spaced_iban(IBAN)
REGON9 = make_regon9("01234567")
REGON14 = make_regon14(REGON9)


# ---- checksum helpers ---------------------------------------------------


def test_generated_numbers_are_valid():
    for pesel in (PESEL_1980, PESEL_2005, PESEL_1899):
        assert pl.is_valid_pesel(pesel), pesel
    assert pl.pesel_birth_date(PESEL_2005) == dt.date(2005, 11, 3)
    assert pl.pesel_birth_date(PESEL_1899) == dt.date(1899, 12, 31)
    for nip in (NIP, NIP_DASHED, NIP_DASHED_3223, NIP_SPACED, "PL" + NIP):
        assert pl.is_valid_nip(nip), nip
    assert pl.is_valid_pl_iban(IBAN)
    assert pl.is_valid_pl_iban(IBAN_SPACED)
    assert pl.is_valid_pl_iban(IBAN[2:])  # bare NRB
    assert pl.is_valid_regon(REGON9)
    assert pl.is_valid_regon(REGON14)


def test_known_published_examples():
    # Widely used sample numbers (not real people).
    assert pl.is_valid_pesel("44051401359")
    assert pl.is_valid_nip("123-456-32-18")
    assert pl.is_valid_pl_iban("PL61 1090 1014 0000 0712 1981 2874")
    assert pl.is_valid_regon("123456785")


def test_bad_checksums_are_rejected():
    assert not pl.is_valid_pesel(bump_last(PESEL_1980))
    assert not pl.is_valid_nip(bump_last(NIP))
    assert not pl.is_valid_pl_iban(bump_last(IBAN))
    assert not pl.is_valid_regon(bump_last(REGON9))
    assert not pl.is_valid_regon(bump_last(REGON14))


def test_pesel_date_must_be_plausible():
    # Correct check digit but impossible dates.
    def with_check(body10: str) -> str:
        weights = (1, 3, 7, 9, 1, 3, 7, 9, 1, 3)
        s = sum(w * int(c) for w, c in zip(weights, body10, strict=True))
        return body10 + str((10 - s % 10) % 10)

    assert not pl.is_valid_pesel(with_check("8013010123"))  # month 13
    assert not pl.is_valid_pesel(with_check("8002300123"))  # 30 February
    assert not pl.is_valid_pesel(with_check("8000100123"))  # month 00
    assert not pl.is_valid_pesel(with_check("0102290123"))  # 29 Feb 1901, not a leap year
    future = make_pesel(dt.date(2150, 1, 1))  # month 41: valid encoding, but in the future
    assert pl.pesel_birth_date(future) == dt.date(2150, 1, 1)
    assert not pl.is_valid_pesel(future, today=dt.date(2026, 12, 6))


def test_nip_check_value_ten_is_invalid():
    # A 9-digit prefix whose weighted sum mod 11 is 10 has no valid check digit.
    prefix = next(
        f"{n:09d}"
        for n in range(100000000, 100001000)
        if sum(w * int(c) for w, c in zip((6, 5, 7, 2, 3, 4, 5, 6, 7), f"{n:09d}", strict=True))
        % 11
        == 10
    )
    assert not any(pl.is_valid_nip(prefix + str(d)) for d in range(10))


# ---- real Presidio, no spaCy model --------------------------------------


@pytest.fixture(scope="module")
def analyzer():
    from presidio_analyzer import AnalyzerEngine
    from presidio_analyzer.nlp_engine import NlpEngineProvider

    provider = NlpEngineProvider(
        nlp_configuration={
            "nlp_engine_name": "no_op",
            "models": [{"lang_code": "en", "model_name": "none"}],
        }
    )
    engine = AnalyzerEngine(nlp_engine=provider.create_engine(), supported_languages=["en"])
    for recognizer in pl.recognizers("en"):
        engine.registry.add_recognizer(recognizer)
    return engine


PL = list(pl.PL_ENTITIES)


def found(analyzer, text, entities=PL):
    return sorted(
        (r.entity_type, text[r.start : r.end])
        for r in analyzer.analyze(text=text, language="en", entities=entities)
    )


@pytest.mark.parametrize("pesel", [PESEL_1980, PESEL_2005, PESEL_1899])
def test_pesel_found(analyzer, pesel):
    assert found(analyzer, f"PESEL: {pesel}, ur. w Krakowie") == [("PL_PESEL", pesel)]


@pytest.mark.parametrize("nip", [NIP, NIP_DASHED, NIP_DASHED_3223, NIP_SPACED, "PL" + NIP])
def test_nip_found_in_all_formats(analyzer, nip):
    assert found(analyzer, f"NIP {nip}.") == [("PL_NIP", nip)]


@pytest.mark.parametrize("iban", [IBAN, IBAN_SPACED, IBAN[2:], spaced_iban(IBAN)[2:]])
def test_pl_iban_found_with_and_without_spaces_and_prefix(analyzer, iban):
    assert found(analyzer, f"Numer konta: {iban} (mBank)") == [("PL_IBAN", iban)]


def test_regon_needs_the_keyword(analyzer):
    assert found(analyzer, f"REGON: {REGON9}") == [("PL_REGON", REGON9)]
    assert found(analyzer, f"regon {REGON14}") == [("PL_REGON", REGON14)]
    assert found(analyzer, f"nr REGON {REGON9}") == [("PL_REGON", REGON9)]
    # A valid 9-digit checksum without the keyword is most likely a phone number.
    assert found(analyzer, f"tel. {REGON9}") == []


def test_invalid_checksums_not_found(analyzer):
    text = (
        f"PESEL {bump_last(PESEL_1980)}, NIP {bump_last(NIP)}, "
        f"konto {bump_last(IBAN)}, REGON {bump_last(REGON9)}"
    )
    assert found(analyzer, text) == []


@pytest.mark.parametrize(
    "text",
    [
        "Zadzwoń: +48 601 234 567 albo 601-234-567.",
        "Phone +48601234567 or 0048601234567.",  # 11 digits after "+" / 13 digits
        "US office (212) 555-0198, 212-555-0198, 2125550198.",
        "Zamówienie nr 12345678901 z dnia 2026-12-06.",  # 11 digits, fails PESEL checksum
        "Order 1234567890 shipped; invoice FV/2026/12/0042.",  # 10 digits, fails NIP checksum
        "Order ORD-20261206-0001, ticket 9876543211.",
        "Tracking 00340434161094042557 delivered.",  # 20 digits
        "Revenue 1 234 567 PLN in Q3; 42 employees.",
    ],
)
def test_ordinary_numbers_are_not_flagged(analyzer, text):
    assert found(analyzer, text) == []


def test_no_match_inside_longer_numbers_or_codes(analyzer):
    # A valid PESEL/NIP embedded in a longer digit run or a code is not a match.
    assert found(analyzer, f"ref 9{PESEL_1980}9 and ORD{PESEL_1980}") == []
    assert found(analyzer, f"id 7{NIP}, SKU-{NIP}-01") == []
    assert found(analyzer, f"tel +{PESEL_1980}") == []


# ---- IBAN_CODE overlap: one placeholder, counted once --------------------


def test_builtin_iban_code_catches_polish_iban(analyzer):
    assert ("IBAN_CODE", IBAN) in found(analyzer, f"IBAN {IBAN}", ["IBAN_CODE"])
    assert ("IBAN_CODE", IBAN_SPACED) in found(analyzer, f"IBAN {IBAN_SPACED}", ["IBAN_CODE"])
    # ...but not the bare NRB, which is what PL_IBAN adds.
    assert found(analyzer, f"konto {IBAN[2:]}", ["IBAN_CODE"]) == []


@pytest.mark.parametrize("iban", [IBAN, IBAN_SPACED])
def test_pl_iban_and_iban_code_do_not_double_count(analyzer, iban):
    entities = ["IBAN_CODE", "PL_IBAN", "CREDIT_CARD", "PHONE_NUMBER"]
    raw = found(analyzer, f"Przelew na {iban} dziś.", entities)
    assert ("IBAN_CODE", iban) in raw and ("PL_IBAN", iban) in raw  # both fire...
    result = rd.redact(f"Przelew na {iban} dziś.", entities, analyzer=analyzer)
    assert result.count == 1  # ...but merge into one placeholder
    assert result.text in ("Przelew na <IBAN_CODE> dziś.", "Przelew na <PL_IBAN> dziś.")
    assert sum(result.entities.values()) == 1
    assert "1090" not in result.text


def test_redact_polish_text_end_to_end(analyzer):
    entities = ["EMAIL_ADDRESS", "IBAN_CODE", *PL]
    text = (
        f"Jan Kowalski, PESEL {PESEL_1980}, NIP firmy {NIP_DASHED}, REGON {REGON9}, "
        f"numer konta {IBAN[2:]}, mail jan@example.pl. Zamówienie 1234567890."
    )
    result = rd.redact(text, entities, analyzer=analyzer)
    assert result.text == (
        "Jan Kowalski, PESEL <PL_PESEL>, NIP firmy <PL_NIP>, REGON <PL_REGON>, "
        "numer konta <PL_IBAN>, mail <EMAIL_ADDRESS>. Zamówienie 1234567890."
    )
    assert result.count == 5
    assert result.entities == {
        "PL_PESEL": 1,
        "PL_NIP": 1,
        "PL_REGON": 1,
        "PL_IBAN": 1,
        "EMAIL_ADDRESS": 1,
    }


# ---- stub analyzer: placeholders and counts ------------------------------


class StubAnalyzer:
    def __init__(self, *findings):
        self.findings = findings

    def analyze(self, text, language, entities=None, **kwargs):
        out = []
        for entity, sub, score in self.findings:
            start = text.find(sub)
            if start >= 0:
                out.append(RecognizerResult(entity, start, start + len(sub), score))
        return out


def test_placeholders_and_counts_with_stub():
    text = f"PESEL {PESEL_1980}, NIP {NIP}, NIP {NIP_DASHED}, konto {IBAN_SPACED}"
    stub = StubAnalyzer(
        ("PL_PESEL", PESEL_1980, 1.0),
        ("PL_NIP", NIP, 1.0),
        ("PL_NIP", NIP_DASHED, 1.0),
        ("PL_IBAN", IBAN_SPACED, 1.0),
        ("IBAN_CODE", IBAN_SPACED, 1.0),
    )
    result = rd.redact(text, PL, analyzer=stub)  # IBAN_CODE not requested -> ignored
    assert result.text == "PESEL <PL_PESEL>, NIP <PL_NIP>, NIP <PL_NIP>, konto <PL_IBAN>"
    assert result.count == 4
    assert result.entities == {"PL_PESEL": 1, "PL_NIP": 2, "PL_IBAN": 1}


# ---- registration in redact._build_analyzer ------------------------------


def test_build_analyzer_registers_polish_recognizers(monkeypatch):
    """`_build_analyzer` adds the Polish recognisers (spaCy swapped for no_op)."""
    import presidio_analyzer.nlp_engine as nlp_engine_mod

    real_provider = nlp_engine_mod.NlpEngineProvider

    def no_op_provider(nlp_configuration):
        return real_provider(
            nlp_configuration={
                "nlp_engine_name": "no_op",
                "models": [{"lang_code": "en", "model_name": "none"}],
            }
        )

    monkeypatch.setattr(nlp_engine_mod, "NlpEngineProvider", no_op_provider)
    engine = rd._build_analyzer("json")  # any importable module passes the model check
    supported = set(engine.get_supported_entities(language="en"))
    assert set(pl.PL_ENTITIES) <= supported
    result = rd.redact(f"PESEL {PESEL_2005}", ["PL_PESEL"], analyzer=engine)
    assert result.text == "PESEL <PL_PESEL>"


def test_example_policy_lists_polish_entities():
    from pathlib import Path

    import yaml

    path = Path(__file__).resolve().parents[1] / "aiadaptiv.example.yaml"
    entities = yaml.safe_load(path.read_text())["redaction"]["entities"]
    assert set(pl.PL_ENTITIES) <= set(entities)
    assert "IBAN_CODE" in entities
