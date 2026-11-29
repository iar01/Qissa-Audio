"""Duration outlier rule.

1. Absolute: shorter than 1 minute or longer than 120 minutes (the ACX per-file limit).
2. Relative, only when the book already has enough active chapters: under half or over
   twice the median of the book's other chapters. The median ignores one existing outlier.
"""

import statistics
from collections.abc import Sequence
from dataclasses import dataclass

from app.analysis.formatting import format_duration


def _limit(seconds: float) -> str:
    """60 -> "1 minute", 7200 -> "120 minutes", 45 -> "45 seconds"."""
    if seconds % 60 == 0:
        minutes = int(seconds // 60)
        return f"{minutes} minute{'s' if minutes != 1 else ''}"
    return f"{seconds:g} seconds"


@dataclass(frozen=True)
class OutlierRules:
    min_seconds: float = 60
    max_seconds: float = 7200
    book_min_chapters: int = 3
    low_ratio: float = 0.5
    high_ratio: float = 2.0


@dataclass(frozen=True)
class OutlierResult:
    is_outlier: bool
    reason: str | None = None


def check_outlier(
    duration_s: float, other_chapters_s: Sequence[float], rules: OutlierRules | None = None
) -> OutlierResult:
    rules = rules or OutlierRules()

    if duration_s < rules.min_seconds:
        return OutlierResult(
            True, f"Shorter than {_limit(rules.min_seconds)}. Usually a test clip or a bad export."
        )
    if duration_s > rules.max_seconds:
        return OutlierResult(
            True, f"Longer than {_limit(rules.max_seconds)}, the retail maximum for one file."
        )

    if len(other_chapters_s) >= rules.book_min_chapters:
        median = statistics.median(other_chapters_s)
        if duration_s < median * rules.low_ratio:
            return OutlierResult(
                True, f"Much shorter than this book's other chapters (median {format_duration(median)})."
            )
        if duration_s > median * rules.high_ratio:
            return OutlierResult(
                True, f"Much longer than this book's other chapters (median {format_duration(median)})."
            )

    return OutlierResult(False)
