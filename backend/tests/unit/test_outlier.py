from app.analysis.outlier import OutlierRules, check_outlier


def test_normal_chapter_with_no_book_is_not_an_outlier() -> None:
    assert check_outlier(1800, []).is_outlier is False


def test_under_one_minute_is_an_outlier() -> None:
    result = check_outlier(45, [])

    assert result.is_outlier is True
    assert (
        result.reason is not None
        and result.reason == "Shorter than 1 minute. Usually a test clip or a bad export."
    )


def test_over_two_hours_is_an_outlier() -> None:
    result = check_outlier(7300, [])

    assert result.is_outlier is True
    assert result.reason == "Longer than 120 minutes, the retail maximum for one file."


def test_book_rule_needs_three_other_chapters() -> None:
    assert check_outlier(300, [1800, 1900]).is_outlier is False


def test_much_shorter_than_book_median_is_an_outlier() -> None:
    result = check_outlier(600, [1800, 1900, 1700])

    assert result.is_outlier is True
    assert result.reason == "Much shorter than this book's other chapters (median 30:00)."


def test_much_longer_than_book_median_is_an_outlier() -> None:
    result = check_outlier(4000, [1800, 1900, 1700])

    assert result.is_outlier is True
    assert result.reason is not None and result.reason.startswith("Much longer")


def test_median_is_not_skewed_by_one_existing_outlier() -> None:
    # Median 1875s, mean 2737s. 3800s is over twice the median, but a mean-based
    # rule would let it through because of the one very long chapter.
    others = [1800, 1850, 1900, 5400]
    assert check_outlier(3800, others).is_outlier is True


def test_rules_are_configurable() -> None:
    rules = OutlierRules(min_seconds=1, max_seconds=10)
    assert check_outlier(5, [], rules).is_outlier is False
    assert check_outlier(11, [], rules).is_outlier is True
