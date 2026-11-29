"""Which file the review screen recommends keeping."""

from datetime import UTC, datetime, timedelta

from app.services.review_service import Candidate, recommend_keeper

EARLIER = datetime(2026, 11, 1, tzinfo=UTC)
LATER = EARLIER + timedelta(days=1)


def test_higher_quality_score_wins_even_if_older() -> None:
    new = Candidate(quality_score=6, meets_retail_spec=False, uploaded_at=LATER)
    existing = Candidate(quality_score=9, meets_retail_spec=True, uploaded_at=EARLIER)

    result = recommend_keeper(new, existing)

    assert result.keep == "existing"
    assert result.reason == "Higher quality score (9/10 against 6/10)."


def test_retail_spec_breaks_a_score_tie() -> None:
    new = Candidate(quality_score=7, meets_retail_spec=True, uploaded_at=EARLIER)
    existing = Candidate(quality_score=7, meets_retail_spec=False, uploaded_at=LATER)

    assert recommend_keeper(new, existing).keep == "new"


def test_newer_take_wins_when_everything_else_is_equal() -> None:
    older = Candidate(quality_score=8, meets_retail_spec=True, uploaded_at=EARLIER)
    newer = Candidate(quality_score=8, meets_retail_spec=True, uploaded_at=LATER)

    assert recommend_keeper(new=newer, existing=older).keep == "new"
    assert recommend_keeper(new=older, existing=newer).keep == "existing"
