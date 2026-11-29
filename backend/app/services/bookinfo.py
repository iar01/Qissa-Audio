"""The book details retailers ask for that have a fixed form: the ISBN and the language.

An ISBN is 10 or 13 digits (the last of an ISBN-10 may be X), and its last digit is a check
digit computed from the others, which catches most typos. Where the dashes go depends on the
country group and the publisher, so dashes a person types or pastes are kept as they are; a
bare number gets the common layout 978-0-1234-5678-9 (ISBN-10: 0-1234-5678-9).
"""

import re

from app.api.errors import AppError

# The languages a book can be in, for now: BCP 47 code -> name.
LANGUAGES: dict[str, str] = {
    "en": "English",
    "ur": "Urdu",
    "ar": "Arabic",
    "hi": "Hindi",
    "es": "Spanish",
    "fr": "French",
    "de": "German",
    "pt": "Portuguese",
    "zh": "Chinese",
    "tr": "Turkish",
}

ISBN_EXAMPLE = "978-0-1234-5678-6"
_GROUPS = {13: (3, 1, 4, 4, 1), 10: (1, 4, 4, 1)}


def _check_digit_ok(digits: str) -> bool:
    if len(digits) == 13:
        total = sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(digits))
        return total % 10 == 0
    total = sum((10 if d in "Xx" else int(d)) * (10 - i) for i, d in enumerate(digits))
    return total % 11 == 0


def _split(digits: str) -> str:
    parts, start = [], 0
    for size in _GROUPS[len(digits)]:
        parts.append(digits[start : start + size])
        start += size
    return "-".join(parts)


def normalize_isbn(text: str) -> str:
    """The ISBN with dashes, or AppError 422 saying what is wrong with it."""
    cleaned = re.sub(r"\s+", "", text).strip("-")
    cleaned = re.sub(r"^ISBN(-1[03])?:?", "", cleaned, flags=re.IGNORECASE)
    if not re.fullmatch(r"[\dXx-]+", cleaned) or re.search(r"[Xx].", cleaned):
        raise AppError(
            422,
            "invalid_isbn",
            f"An ISBN is made of digits only (an ISBN-10 may end in X), for example {ISBN_EXAMPLE}.",
        )
    digits = cleaned.replace("-", "").upper()
    if len(digits) not in _GROUPS or (len(digits) == 13 and "X" in digits):
        raise AppError(
            422,
            "invalid_isbn",
            f"An ISBN has 13 digits (older ones 10), for example {ISBN_EXAMPLE}. This one has {len(digits)}.",
        )
    if len(digits) == 13 and not digits.startswith(("978", "979")):
        raise AppError(422, "invalid_isbn", "A 13-digit ISBN starts with 978 or 979.")
    if not _check_digit_ok(digits):
        raise AppError(
            422,
            "invalid_isbn",
            "The last digit does not match the rest of the number, so a digit is probably mistyped."
            " Copy the ISBN again from your ISBN agency.",
        )
    groups = [g for g in cleaned.upper().split("-") if g]
    if "-" in cleaned and len(groups) == len(_GROUPS[len(digits)]):
        return "-".join(groups)  # the dashes as given
    return _split(digits)
