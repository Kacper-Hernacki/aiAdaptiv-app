"""Polish identifiers for Presidio redaction (PLAN.md step 11).

Pattern recognisers with checksum validation, so they run on the existing
English spaCy pipeline and need no Polish NLP model:

- `PL_PESEL`  national ID: 11 digits, weights 1-3-7-9, plausible birth date
  (century encoded in the month: +80 1800s, +0 1900s, +20 2000s, +40 2100s,
  +60 2200s), not in the future.
- `PL_NIP`    tax ID: 10 digits, plain or grouped with dashes/spaces
  (123-456-78-90, 123-45-67-890), optional `PL` prefix; weights 6-5-7-2-3-4-5-6-7.
- `PL_IBAN`   bank account: `PL` + 26 digits (spaces allowed between groups),
  or the bare 26-digit NRB that Polish documents often use; ISO 13616 mod-97.
  Presidio's built-in `IBAN_CODE` also catches `PL…` IBANs; when both fire on
  the same text, `redact._merge` folds them into one placeholder, counted once.
- `PL_REGON`  business ID: 9 or 14 digits with checksum. Only matched right
  after the word "REGON", because 9-digit numbers are mostly phone numbers.

A match whose checksum (or date) fails is dropped. Polish personal names are
out of scope: they need a Polish NER model (see docs/policy.md).
"""

from __future__ import annotations

import datetime as dt

from presidio_analyzer import Pattern, PatternRecognizer

PL_ENTITIES = ("PL_PESEL", "PL_NIP", "PL_IBAN", "PL_REGON")

# Not preceded by a letter/digit/underscore, "+" (phone prefix) or "<digit>-";
# not followed by a letter/digit/underscore or "-<digit>". Keeps the recognisers
# off fragments of longer numbers, phone numbers and order codes like ORD12345678901.
_START = r"(?<![\w+]|\d-)"
_END = r"(?![\w]|-\d)"


def _digits(text: str) -> str:
    return "".join(ch for ch in text if ch.isdigit())


# ---- checksums ----------------------------------------------------------

_PESEL_WEIGHTS = (1, 3, 7, 9, 1, 3, 7, 9, 1, 3)
_PESEL_CENTURY = {0: 1900, 20: 2000, 40: 2100, 60: 2200, 80: 1800}


def pesel_birth_date(pesel: str) -> dt.date | None:
    """The birth date encoded in a PESEL, or None if it is not a real date."""
    year, month, day = int(pesel[0:2]), int(pesel[2:4]), int(pesel[4:6])
    offset = (month - 1) // 20 * 20 if month else -1
    century = _PESEL_CENTURY.get(offset)
    if century is None:
        return None
    try:
        return dt.date(century + year, month - offset, day)
    except ValueError:
        return None


def is_valid_pesel(text: str, *, today: dt.date | None = None) -> bool:
    if len(text) != 11 or not text.isdigit():
        return False
    d = [int(c) for c in text]
    check = (10 - sum(w * x for w, x in zip(_PESEL_WEIGHTS, d, strict=False)) % 10) % 10
    if check != d[10]:
        return False
    born = pesel_birth_date(text)
    return born is not None and born <= (today or dt.date.today())


_NIP_WEIGHTS = (6, 5, 7, 2, 3, 4, 5, 6, 7)


def is_valid_nip(text: str) -> bool:
    digits = _digits(text)
    if len(digits) != 10:
        return False
    d = [int(c) for c in digits]
    check = sum(w * x for w, x in zip(_NIP_WEIGHTS, d, strict=False)) % 11
    return check != 10 and check == d[9]


def is_valid_pl_iban(text: str) -> bool:
    compact = "".join(text.split()).upper()
    compact = compact.removeprefix("PL")
    if len(compact) != 26 or not compact.isdigit():
        return False
    # ISO 13616: move "PL" + check digits to the end, P=25, L=21, then mod 97 == 1.
    return int(compact[2:] + "2521" + compact[:2]) % 97 == 1


_REGON9_WEIGHTS = (8, 9, 2, 3, 4, 5, 6, 7)
_REGON14_WEIGHTS = (2, 4, 8, 5, 0, 9, 7, 3, 6, 1, 2, 4, 8)


def _regon_check(digits: str, weights: tuple[int, ...]) -> bool:
    check = sum(w * int(x) for w, x in zip(weights, digits, strict=False)) % 11 % 10
    return check == int(digits[len(weights)])


def is_valid_regon(text: str) -> bool:
    digits = _digits(text)
    if len(digits) == 9:
        return _regon_check(digits, _REGON9_WEIGHTS)
    if len(digits) == 14:
        return _regon_check(digits[:9], _REGON9_WEIGHTS) and _regon_check(digits, _REGON14_WEIGHTS)
    return False


# ---- recognisers --------------------------------------------------------


class PlPeselChecksumRecognizer(PatternRecognizer):
    PATTERNS = [Pattern("PL_PESEL", _START + r"\d{11}" + _END, 0.4)]
    CONTEXT = ["pesel", "numer pesel", "nr pesel", "identyfikator", "urodzony", "urodzona"]

    def __init__(self, supported_language: str = "en") -> None:
        super().__init__(
            supported_entity="PL_PESEL",
            name="PlPeselChecksumRecognizer",
            patterns=self.PATTERNS,
            context=self.CONTEXT,
            supported_language=supported_language,
        )

    def validate_result(self, pattern_text: str) -> bool:
        return is_valid_pesel(pattern_text)


class PlNipChecksumRecognizer(PatternRecognizer):
    PATTERNS = [
        Pattern(
            "PL_NIP",
            _START + r"(?:PL ?)?\d{3}[- ]?\d{3}[- ]?\d{2}[- ]?\d{2}" + _END,
            0.3,
        ),
        Pattern(
            "PL_NIP (3-2-2-3)", _START + r"(?:PL ?)?\d{3}[- ]\d{2}[- ]\d{2}[- ]\d{3}" + _END, 0.3
        ),
    ]
    CONTEXT = ["nip", "numer nip", "nr nip", "numer identyfikacji podatkowej", "vat", "podatnik"]

    def __init__(self, supported_language: str = "en") -> None:
        super().__init__(
            supported_entity="PL_NIP",
            name="PlNipChecksumRecognizer",
            patterns=self.PATTERNS,
            context=self.CONTEXT,
            supported_language=supported_language,
        )

    def validate_result(self, pattern_text: str) -> bool:
        return is_valid_nip(pattern_text)


class PlIbanChecksumRecognizer(PatternRecognizer):
    PATTERNS = [Pattern("PL_IBAN", _START + r"(?:PL ?)?\d{2}(?: ?\d{4}){6}" + _END, 0.3)]
    CONTEXT = [
        "numer konta",
        "nr konta",
        "konto",
        "rachunek",
        "numer rachunku",
        "nr rachunku",
        "iban",
        "przelew",
    ]

    def __init__(self, supported_language: str = "en") -> None:
        super().__init__(
            supported_entity="PL_IBAN",
            name="PlIbanChecksumRecognizer",
            patterns=self.PATTERNS,
            context=self.CONTEXT,
            supported_language=supported_language,
        )

    def validate_result(self, pattern_text: str) -> bool:
        return is_valid_pl_iban(pattern_text)


class PlRegonChecksumRecognizer(PatternRecognizer):
    # Variable-length lookbehind (Presidio compiles with the `regex` module):
    # the number must follow "REGON" (optionally "REGON:", "REGON nr", "REGONu").
    PATTERNS = [
        Pattern(
            "PL_REGON",
            r"(?<=\bREGON\w{0,2}[\s:.]{0,3}(?:nr\.?\s{0,2})?)(?:\d{14}|\d{9})" + _END,
            0.3,
        )
    ]
    CONTEXT = ["regon", "numer regon", "nr regon"]

    def __init__(self, supported_language: str = "en") -> None:
        super().__init__(
            supported_entity="PL_REGON",
            name="PlRegonChecksumRecognizer",
            patterns=self.PATTERNS,
            context=self.CONTEXT,
            supported_language=supported_language,
        )

    def validate_result(self, pattern_text: str) -> bool:
        return is_valid_regon(pattern_text)


def recognizers(language: str = "en") -> list[PatternRecognizer]:
    """The Polish recognisers, registered for `language` (the analyzer's language)."""
    return [
        PlPeselChecksumRecognizer(language),
        PlNipChecksumRecognizer(language),
        PlIbanChecksumRecognizer(language),
        PlRegonChecksumRecognizer(language),
    ]
