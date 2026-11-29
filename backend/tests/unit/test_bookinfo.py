"""ISBN checks and formatting, and the language list."""

import typing

import pytest

from app.api.books import Language
from app.api.errors import AppError
from app.services.bookinfo import LANGUAGES, normalize_isbn


def test_a_bare_number_gets_dashes() -> None:
    assert normalize_isbn("9780306406157") == "978-0-3064-0615-7"
    assert normalize_isbn("0306406152") == "0-3064-0615-2"


def test_pasted_dashes_are_kept() -> None:
    assert normalize_isbn("978-0-306-40615-7") == "978-0-306-40615-7"
    assert normalize_isbn(" ISBN 978 0 306 40615 7 ") == "978-0-3064-0615-7"
    assert normalize_isbn("0-8044-2957-x") == "0-8044-2957-X"


@pytest.mark.parametrize(
    ("text", "says"),
    [
        ("978030640615", "This one has 12"),
        ("9780306406158", "last digit does not match"),
        ("1230306406157", "starts with 978 or 979"),
        ("978-0-306-4o615-7", "digits only"),
    ],
)
def test_a_wrong_isbn_says_what_is_wrong(text: str, says: str) -> None:
    with pytest.raises(AppError) as caught:
        normalize_isbn(text)
    assert caught.value.code == "invalid_isbn"
    assert says in caught.value.message


def test_the_api_accepts_exactly_the_listed_languages() -> None:
    assert set(typing.get_args(Language)) == set(LANGUAGES)
